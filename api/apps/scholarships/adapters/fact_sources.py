"""Looks up the facts the rules may ask about, for many people at once.

The records belong to other modules and open only to their own staff, so all of it runs as the system. The caller has
settled who may learn what, and shows nobody a value found here. A fact that cannot be read for certain is left out.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from django.db.models import BooleanField, Count, F, Func, Q

from apps.beneficiaries.models import Beneficiary
from apps.education.models import AcademicRecord
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.adapters.counties import county_code
from apps.scholarships.domain.enums import AwardState, ChecklistStatus
from apps.scholarships.domain.facts import (
    Fact,
    Facts,
    FactSource,
    FactSpec,
    FactType,
    FactValue,
    known_facts,
    spec_of,
)
from apps.scholarships.models import ApplicationChecklistItem, BeneficiaryFactAttestation, ScholarshipAward
from apps.scholarships.services.case_text import read_sealed_codes
from apps.surveys.models import SurveyInstrumentVersion, SurveySubmission
from apps.surveys.services.definitions import DEFINITION


@dataclass(frozen=True, slots=True)
class FactSubject:
    beneficiary_id: uuid.UUID
    # None when nobody has applied yet, as when rules are tried out before a cycle opens.
    application_id: uuid.UUID | None = None


type _Found = dict[str, Fact | None]


@dataclass(frozen=True, slots=True)
class _Person:
    subject: FactSubject
    kept: Beneficiary
    # Every record merged together for this person.
    records: frozenset[uuid.UUID]


def _people(subjects: Sequence[FactSubject]) -> list[_Person]:
    rows = {
        row.pk: row
        for row in Beneficiary.objects.filter(pk__in={one.beneficiary_id for one in subjects}).select_related(
            "school", "merged_into__school"
        )
    }
    kept = {pk: row.merged_into or row for pk, row in rows.items()}
    kept_ids = {row.pk for row in kept.values()}
    groups: defaultdict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for pk, merged_into in Beneficiary.objects.filter(Q(pk__in=kept_ids) | Q(merged_into__in=kept_ids)).values_list(
        "pk", "merged_into_id"
    ):
        groups[merged_into or pk].add(pk)
    return [
        _Person(one, kept[one.beneficiary_id], frozenset(groups[kept[one.beneficiary_id].pk]))
        for one in subjects
        if one.beneficiary_id in kept
    ]


class _IsMinor(Func):
    """The one answer the whole system gives. Anyone whose age is not certain counts as a minor."""

    function = "app_beneficiary_is_minor"
    output_field = BooleanField()


def _from_record(person: _Person, minors: Collection[uuid.UUID]) -> _Found:
    row = person.kept
    code = county_code(row.county)
    return {
        "beneficiary.stage": Fact(row.stage),
        "beneficiary.status": Fact(row.status),
        "beneficiary.is_minor": Fact(row.pk in minors, is_verified=row.dob_verified_at is not None),
        "beneficiary.county_code": Fact(code) if code else None,
        "school.school_type": Fact(row.school.category) if row.school else None,
    }


def _latest_results(records: Iterable[uuid.UUID]) -> dict[uuid.UUID, AcademicRecord]:
    rows = AcademicRecord.objects.filter(
        beneficiary__in=records, superseded_by__isnull=True, is_withdrawn=False
    ).order_by("recorded_on", "created_at", "pk")
    return {row.beneficiary_id: row for row in rows}


def _results(person: _Person, latest: Mapping[uuid.UUID, AcademicRecord]) -> _Found:
    rows = [latest[record] for record in person.records if record in latest]
    newest = max(rows, key=lambda row: (row.recorded_on, row.created_at, row.pk), default=None)
    # An earlier term is not used when the latest one has no points: it would be passed off as the latest.
    points = None if newest is None or newest.grade_points is None else int(newest.grade_points * 100)
    return {"education.latest_term_mean_points_x100": None if points is None else Fact(points)}


def _awards(person: _Person, awards: Mapping[uuid.UUID, Sequence[ScholarshipAward]]) -> _Found:
    others = [
        award
        for record in person.records
        for award in awards.get(record, ())
        if award.application_id != person.subject.application_id
    ]
    return {
        "scholarships.prior_award_count": Fact(len(others)),
        "scholarships.active_award_exists": Fact(
            any(award.state in (AwardState.ACTIVE.value, AwardState.ON_HOLD.value) for award in others)
        ),
    }


def survey_answer(spec: FactSpec, submission: SurveySubmission) -> FactValue | None:
    """What this person said, or None unless the survey marked the question as safe to use and they gave an answer the
    catalog accepts."""
    version = SurveyInstrumentVersion.objects.get(
        instrument=submission.instrument_id, template_version=submission.template_version
    )
    questions = DEFINITION.validate_python(version.definition).questions
    if not any(one.id == spec.survey_question_id and one.eligibility_safe for one in questions):
        return None
    answer = submission.structured_answers_json.get(spec.survey_question_id)
    # Written any other way than the database spells the number, the two would not be seen as equal.
    if spec.type == FactType.INTEGER and isinstance(answer, str) and answer.isdecimal() and str(int(answer)) == answer:
        answer = int(answer)
    return answer if isinstance(answer, int | str) and spec.accepts(answer) else None


def _attested(records: Iterable[uuid.UUID]) -> Callable[[_Person], _Found]:
    latest: defaultdict[uuid.UUID, dict[str, BeneficiaryFactAttestation]] = defaultdict(dict)
    for row in BeneficiaryFactAttestation.objects.filter(beneficiary__in=records).order_by(
        "effective_on", "attested_at", "pk"
    ):
        latest[row.beneficiary_id][row.fact_key] = row
    rows = [row for mine in latest.values() for row in mine.values()]
    opened = read_sealed_codes([(row.beneficiary_id, row.sealed_value) for row in rows])
    # None once the person was erased, so the fact counts as not known.
    values: dict[uuid.UUID, FactValue | None] = {
        row.pk: None if codes is None else codes["value"] for row, codes in zip(rows, opened, strict=True)
    }

    def find(person: _Person) -> _Found:
        mine = [row for record in person.records for row in latest.get(record, {}).values()]
        mine.sort(key=lambda row: (row.effective_on, row.attested_at, row.pk))
        return {
            row.fact_key: None
            if (value := values[row.pk]) is None
            else Fact(value, is_verified=spec_of(row.fact_key).source != FactSource.SELF_REPORTED)
            for row in mine
        }

    return find


def resolve_facts(subjects: Sequence[FactSubject]) -> dict[FactSubject, Facts]:
    with rls_transaction(SYSTEM_CONTEXT):
        people = _people(subjects)
        records = {record for person in people for record in person.records}
        minors = set(
            Beneficiary.objects.filter(_IsMinor(F("pk")), pk__in={person.kept.pk for person in people}).values_list(
                "pk", flat=True
            )
        )
        results = _latest_results(records)
        awards: defaultdict[uuid.UUID, list[ScholarshipAward]] = defaultdict(list)
        for award in ScholarshipAward.objects.filter(
            application__beneficiary__in=records, activated_at__isnull=False
        ).select_related("application"):
            awards[award.application.beneficiary_id].append(award)
        applications = {one.application_id for one in subjects if one.application_id is not None}
        verified = dict(
            ApplicationChecklistItem.objects.filter(
                application__in=applications, is_required=True, status=ChecklistStatus.VERIFIED.value
            )
            .values_list("application_id")
            .annotate(items=Count("pk"))
        )
        attested = _attested(records)
        found: dict[FactSubject, Facts] = {}
        for person in people:
            application = person.subject.application_id
            values: _Found = {
                **_from_record(person, minors),
                **_results(person, results),
                **_awards(person, awards),
                "documents.required_count_verified": None
                if application is None
                else Fact(verified.get(application, 0)),
                **attested(person),
            }
            found[person.subject] = known_facts(values)
        return found
