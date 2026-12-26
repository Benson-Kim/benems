"""Looks up the facts the rules may ask about, for many people at once.

The records belong to other modules and open only to their own staff, so all of it runs as the system. The caller has
settled who may learn what, and shows nobody a value found here. A fact that cannot be read for certain is left out.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from django.db.models import Count, Q

from apps.beneficiaries.domain.majority import is_adult
from apps.beneficiaries.models import Beneficiary
from apps.education.models import AcademicRecord
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.adapters.counties import county_code
from apps.scholarships.domain.enums import AwardState, ChecklistStatus
from apps.scholarships.domain.facts import FACT_CATALOG, Fact, Facts, FactSource, FactSpec, FactType, known_facts
from apps.scholarships.models import ApplicationChecklistItem, BeneficiaryFactAttestation, ScholarshipAward
from apps.surveys.domain.definition import Definition
from apps.surveys.models import SurveyInstrumentVersion, SurveySubmission
from apps.surveys.services.definitions import DEFINITION

_SURVEY_SPECS = tuple(spec for spec in FACT_CATALOG.values() if spec.source == FactSource.SELF_REPORTED)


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


def _from_record(person: _Person, today: date) -> _Found:
    row = person.kept
    is_dated = row.date_of_birth is not None or row.birth_year is not None
    code = county_code(row.county)
    return {
        "beneficiary.stage": Fact(row.stage),
        "beneficiary.status": Fact(row.status),
        "beneficiary.is_minor": Fact(
            not is_adult(row.date_of_birth, row.birth_year, today), is_verified=row.dob_verified_at is not None
        )
        if is_dated
        else None,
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


def _asks_for(spec: FactSpec, definition: Definition) -> bool:
    return any(one.id == spec.survey_question_id and one.eligibility_safe for one in definition.questions)


def _answer(spec: FactSpec, answers: Mapping[str, object]) -> Fact | None:
    answer = answers.get(spec.survey_question_id)
    if spec.type == FactType.INTEGER and isinstance(answer, str) and answer.isascii() and answer.isdecimal():
        answer = int(answer)
    if not isinstance(answer, int | str) or not spec.accepts(answer):
        return None
    return Fact(answer, is_verified=False)


def _survey_facts(records: Iterable[uuid.UUID]) -> Callable[[_Person], _Found]:
    """Each fact from the newest survey that asked for it, and left out when that one gave no usable answer: an older
    answer may no longer be true. Anonymous answers belong to nobody and are never read."""
    sent = list(SurveySubmission.objects.filter(beneficiary__in=records).order_by("-submitted_at", "-pk"))
    wanted = {(row.instrument_id, row.template_version) for row in sent}
    definitions = {
        (version.instrument_id, version.template_version): DEFINITION.validate_python(version.definition)
        for version in SurveyInstrumentVersion.objects.filter(instrument__in={instrument for instrument, _ in wanted})
        if (version.instrument_id, version.template_version) in wanted
    }
    by_person: defaultdict[uuid.UUID, list[SurveySubmission]] = defaultdict(list)
    for row in sent:
        by_person[row.beneficiary_id].append(row)

    def find(person: _Person) -> _Found:
        mine = sorted(
            (row for record in person.records for row in by_person.get(record, ())),
            key=lambda row: (row.submitted_at, row.pk),
            reverse=True,
        )
        found: _Found = {}
        for row in mine:
            definition = definitions[row.instrument_id, row.template_version]
            for spec in _SURVEY_SPECS:
                if spec.key not in found and _asks_for(spec, definition):
                    found[spec.key] = _answer(spec, row.structured_answers_json)
        return found

    return find


def _attested(records: Iterable[uuid.UUID]) -> Callable[[_Person], _Found]:
    latest: defaultdict[uuid.UUID, dict[str, BeneficiaryFactAttestation]] = defaultdict(dict)
    for row in BeneficiaryFactAttestation.objects.filter(beneficiary__in=records).order_by(
        "effective_on", "attested_at", "pk"
    ):
        latest[row.beneficiary_id][row.fact_key] = row

    def find(person: _Person) -> _Found:
        mine = [row for record in person.records for row in latest.get(record, {}).values()]
        mine.sort(key=lambda row: (row.effective_on, row.attested_at, row.pk))
        return {row.fact_key: Fact(row.coded_value_json) for row in mine}

    return find


def resolve_facts(subjects: Sequence[FactSubject], today: date) -> dict[FactSubject, Facts]:
    with rls_transaction(SYSTEM_CONTEXT):
        people = _people(subjects)
        records = {record for person in people for record in person.records}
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
        from_surveys, attested = _survey_facts(records), _attested(records)
        found: dict[FactSubject, Facts] = {}
        for person in people:
            application = person.subject.application_id
            values: _Found = {
                **_from_record(person, today),
                **_results(person, results),
                **_awards(person, awards),
                "documents.required_count_verified": None
                if application is None
                else Fact(verified.get(application, 0)),
                **from_surveys(person),
                **attested(person),
            }
            found[person.subject] = known_facts(values)
        return found
