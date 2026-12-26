"""Facts about a graduate that no record holds, vouched for by a member of staff with no tie to them."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import date, datetime

from apps.beneficiaries.services.sealed_text import seal_text
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.scholarships.adapters.graduate_directory import graduate_directory
from apps.scholarships.domain.enums import ApplicationState
from apps.scholarships.domain.facts import FactValue, check_attested
from apps.scholarships.domain.rules import UNDECIDED, WITH_STAFF, programme_date
from apps.scholarships.models import BeneficiaryFactAttestation, ScholarshipApplication
from apps.scholarships.services.context import BENEFICIARY, Caller, finish, linked_people, share_cycle, writing
from apps.scholarships.services.evaluations import canonical, evaluate_application
from apps.surveys.models import SurveySubmission


@dataclass(frozen=True, slots=True)
class Attested:
    fact_key: str
    value: FactValue
    effective_on: date
    evidence_note: str = ""
    source_ref: str = ""
    survey_submission_id: uuid.UUID | None = None


def _answers_digest(submission_id: uuid.UUID, records: frozenset[uuid.UUID]) -> str:
    submission = SurveySubmission.objects.filter(pk=submission_id, beneficiary__in=records).first()
    if submission is None:
        raise ValidationError("Choose a survey this person answered.")
    return hashlib.sha256(canonical(submission.structured_answers_json)).hexdigest()


def _lock_open_cases(caller: Caller, records: frozenset[uuid.UUID]) -> list[tuple[ScholarshipApplication, uuid.UUID]]:
    """This person's applications that rules are judging, each with the rules in force.

    Those still with the graduate are locked too: one being sent would otherwise be judged without the new fact."""
    with caller.elevated():
        waiting = ScholarshipApplication.objects.filter(
            beneficiary__in=records, archived_at__isnull=True, state__in=[state.value for state in UNDECIDED]
        )
        rubrics = {
            cycle_id: share_cycle(cycle_id).active_rubric_version_id
            for cycle_id in waiting.order_by("cycle_id").values_list("cycle_id", flat=True).distinct()
        }
        assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "scholarship application")
        locked = waiting.filter(cycle__in=rubrics).select_for_update().order_by("pk")
        return [
            (app, rubric_id)
            for app in locked
            if ApplicationState(app.state) in WITH_STAFF and (rubric_id := rubrics[app.cycle_id]) is not None
        ]


def attest_fact(
    user: AppUser, beneficiary_id: uuid.UUID, attested: Attested, *, now: datetime
) -> BeneficiaryFactAttestation:
    spec = check_attested(attested.fact_key, attested.value)
    if attested.effective_on > programme_date(now):
        raise ValidationError("Give the day the fact became true, not one still to come.")
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        graduate = graduate_directory().get(beneficiary_id)
        if graduate is None or not graduate.is_active:
            raise NotFoundError("Beneficiary not found.")
        if graduate.is_merged:
            raise ValidationError("This record was merged into another one. Use the record that was kept.")
        records = graduate_directory().person(beneficiary_id).record_ids
        with caller.elevated():
            if user.pk in linked_people(beneficiary_id):
                raise PermissionDeniedError("Nobody attests a fact about themselves.")
            digest = _answers_digest(attested.survey_submission_id, records) if attested.survey_submission_id else ""
            row = BeneficiaryFactAttestation(
                beneficiary_id=beneficiary_id,
                fact_key=spec.key,
                coded_value_json=attested.value,
                source_survey_submission_id=attested.survey_submission_id,
                source_answers_sha256=digest,
                effective_on=attested.effective_on,
                attested_by=user,
                attested_at=now,
            )
        open_cases = _lock_open_cases(caller, records)
        with caller.elevated():
            row.sealed_evidence_note = seal_text(beneficiary_id, attested.evidence_note)
            row.sealed_source_ref = seal_text(beneficiary_id, attested.source_ref)
            row.save(force_insert=True)
        for app, rubric_id in open_cases:
            evaluate_application(caller, app, rubric_id)
        finish(
            caller,
            decision,
            "scholarship.fact.attest",
            BENEFICIARY,
            beneficiary_id,
            {"attestation_id": str(row.pk), "fact_key": spec.key, "evaluated": len(open_cases)},
        )
        return row
