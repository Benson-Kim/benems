"""Facts about a graduate that no record holds, vouched for by a member of staff with no tie to them."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import date, datetime

from apps.beneficiaries.services.sealed_text import seal_text
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.scholarships.adapters.fact_sources import survey_answer
from apps.scholarships.adapters.graduate_directory import graduate_directory
from apps.scholarships.domain.enums import ApplicationState
from apps.scholarships.domain.facts import FactSource, FactSpec, FactValue, check_attested
from apps.scholarships.domain.rules import UNDECIDED, WITH_STAFF, programme_date
from apps.scholarships.models import BeneficiaryFactAttestation, ScholarshipApplication
from apps.scholarships.services.case_text import seal_codes
from apps.scholarships.services.context import (
    BENEFICIARY,
    Caller,
    finish,
    has_person_conflict,
    share_cycle,
    writing,
)
from apps.scholarships.services.evaluations import NONCE_BYTES, evaluate_application, salted_digest
from apps.surveys.models import SurveySubmission

# Enough for the longest value a fact may have.
VALUE_ROOM = 64


@dataclass(frozen=True, slots=True)
class Attested:
    fact_key: str
    value: FactValue
    effective_on: date
    evidence_note: str = ""
    source_ref: str = ""
    survey_submission_id: uuid.UUID | None = None


def _rest_on_survey(
    row: BeneficiaryFactAttestation, spec: FactSpec, submission_id: uuid.UUID | None, records: frozenset[uuid.UUID]
) -> None:
    """Pin the answers the fact was read from. What someone said in a survey counts only this way, so that writing a
    new survey can never change how anyone is judged."""
    is_answer = spec.source == FactSource.SELF_REPORTED
    if submission_id is None:
        if is_answer:
            raise ValidationError("Choose the survey in which this person said so.")
        return
    submission = SurveySubmission.objects.filter(pk=submission_id, beneficiary__in=records).first()
    if submission is None:
        raise ValidationError("Choose a survey this person answered.")
    if is_answer and survey_answer(spec, submission) != row.coded_value_json:
        raise ValidationError("This is not what the person answered to a question that may be used for eligibility.")
    nonce = secrets.token_bytes(NONCE_BYTES)
    row.source_survey_submission = submission
    row.source_answers_sha256 = salted_digest(nonce, submission.structured_answers_json)
    row.sealed_answers_nonce = seal_text(row.beneficiary_id, nonce.hex())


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
        row = BeneficiaryFactAttestation(
            beneficiary_id=beneficiary_id,
            fact_key=spec.key,
            coded_value_json=attested.value,
            effective_on=attested.effective_on,
            attested_by=user,
            attested_at=now,
        )
        open_cases = _lock_open_cases(caller, records)
        # Asked under the locks, so a conflict declared on one of these cases meanwhile is seen.
        if has_person_conflict(beneficiary_id):
            raise PermissionDeniedError(
                "Nobody attests a fact about themselves, or about someone they have a conflict of interest with."
            )
        with caller.elevated():
            _rest_on_survey(row, spec, attested.survey_submission_id, records)
            row.sealed_value = seal_codes(beneficiary_id, {"value": attested.value}, room=VALUE_ROOM)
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
