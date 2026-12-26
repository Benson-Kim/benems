"""A graduate answering the surveys sent to them.

Nothing here tells when an anonymous survey was answered: the assignment keeps its opening time, the audit event
names the campaign only, no message is queued, and the stored answers carry the campaign's last day.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from django.db.models import QuerySet
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.access import own_beneficiary
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND, reveal, seal_text
from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.identity.domain.policy import RULES, Action
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_actor
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.records import VersionGuard
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.retention.services.locks import lock_subject
from apps.retention.services.subject_keys import refuse_if_erased
from apps.surveys.domain.answers import Accepted, accept, check_draft
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.questions import Answers
from apps.surveys.domain.text import scrub
from apps.surveys.models import (
    SurveyAnonymousResponse,
    SurveyAssignment,
    SurveyCampaign,
    SurveyDocumentLink,
    SurveyDraft,
    SurveySubmission,
)
from apps.surveys.services.campaigns import definition_of
from apps.surveys.services.context import Caller, Step, before_locking, find, hold_campaign, reading

ASSIGNMENT = "survey_assignment"
SUBMISSION = "survey_submission"
CAMPAIGN = "survey_campaign"
_WHAT = "Survey"
_NEWEST = Keyset("own-surveys", ("-created_at", "-id"))
# In place of the request's own id, which the server's log ties to an account and a moment.
WITHHELD_REQUEST = "withheld"


@dataclass(frozen=True, slots=True)
class OwnSurvey:
    assignment: SurveyAssignment
    definition: Definition
    # What they have entered so far. Empty once sent.
    answers: Answers


@dataclass(frozen=True, slots=True)
class _Desk:
    """One survey, held for the person answering it."""

    caller: Caller
    beneficiary: Beneficiary
    campaign: SurveyCampaign
    assignment: SurveyAssignment


def _own(caller: Caller) -> Beneficiary:
    return own_beneficiary(caller.user, Action.PORTAL_SURVEY_SUBMIT, caller.now)


def _assignments(own: Beneficiary) -> QuerySet[SurveyAssignment]:
    return SurveyAssignment.objects.filter(beneficiary=own).select_related("campaign")


def _draft_answers(assignment: SurveyAssignment) -> Answers:
    draft = SurveyDraft.objects.filter(assignment=assignment).first()
    if draft is None:
        return {}
    reveal([draft], "sealed_answers")
    answers: Answers = json.loads(draft.sealed_answers)
    return answers


def _role(caller: Caller) -> str:
    roles = RULES[Action.PORTAL_SURVEY_SUBMIT].roles
    return next((g.role.value for g in load_actor(caller.user).grants if g.role in roles), "")


def list_own_surveys(user: AppUser, *, cursor: str | None, limit: int, now: datetime) -> CursorPage[SurveyAssignment]:
    with reading(user, now) as caller:
        return cursor_page(_assignments(_own(caller)), _NEWEST, cursor=cursor, limit=limit)


def get_own_survey(user: AppUser, assignment_id: uuid.UUID, *, now: datetime) -> OwnSurvey:
    with reading(user, now) as caller:
        assignment = find(_assignments(_own(caller)), assignment_id, _WHAT)
        return OwnSurvey(assignment, definition_of(assignment.campaign), _draft_answers(assignment))


@contextmanager
def _answering(user: AppUser, assignment_id: uuid.UUID, expected: VersionGuard, now: datetime) -> Iterator[_Desk]:
    """Saving a draft and sending the answers both hold the assignment, so a draft that arrives late finds the
    survey already sent and changes nothing."""
    with reading(user, now) as caller:
        own = _own(caller)
        campaign_id = find(_assignments(own), assignment_id, _WHAT).campaign_id
        with caller.elevated():
            lock_subject(SUBJECT_KIND, own.pk)
            caller.hold_own_account()
            if not Beneficiary.objects.filter(pk=own.pk, user=user, archived_at__isnull=True).exists():
                raise NotFoundError(f"{_WHAT} not found.")
            refuse_if_erased(SUBJECT_KIND, own.pk)
            campaign = hold_campaign(campaign_id)
            before_locking(Step.ASSIGNMENT, [assignment_id])
            assignment = find(
                SurveyAssignment.objects.select_for_update().filter(beneficiary=own), assignment_id, _WHAT
            )
            assignment.require_open()
            if not campaign.takes_answers(timezone.localdate(now)):
                raise ConflictError("This survey has closed, so it takes no more answers.")
            expected.check(assignment.version)
            assignment.campaign = campaign
            yield _Desk(caller, own, campaign, assignment)


def save_own_draft(
    user: AppUser, assignment_id: uuid.UUID, given: Mapping[str, object], *, expected: VersionGuard, now: datetime
) -> OwnSurvey:
    """Not audited: saving is automatic, and a record of each time would show when an anonymous survey was
    being answered."""
    with _answering(user, assignment_id, expected, now) as desk:
        definition = definition_of(desk.campaign)
        answers = check_draft(definition, given, timezone.localdate(now))
        before_locking(Step.DRAFT)
        kept = {
            "sealed_answers": seal_text(desk.beneficiary.pk, json.dumps(answers, ensure_ascii=False)),
            "expires_on": SurveyDraft.last_day(timezone.localdate(now), desk.campaign.closes_on),
        }
        SurveyDraft.objects.update_or_create(
            assignment=desk.assignment, defaults=kept, create_defaults={**kept, "beneficiary": desk.beneficiary}
        )
        desk.assignment.touch(now)
        return OwnSurvey(desk.assignment, definition, answers)


def _hold_files(desk: _Desk, files: Mapping[str, list[str]]) -> dict[uuid.UUID, Document]:
    """The files named, each one checked, added by this person for this survey, and not sent before."""
    named = [uuid.UUID(document_id) for ids in files.values() for document_id in ids]
    if not named:
        return {}
    if len(set(named)) != len(named):
        raise ValidationError("A file can answer one question only.")
    before_locking(Step.DOCUMENT)
    found = {
        document.pk: document
        for document in Document.objects.select_for_update(no_key=True)
        .filter(
            pk__in=named,
            purpose=Purpose.SURVEY_EVIDENCE.value,
            subject_type=ASSIGNMENT,
            subject_id=desk.assignment.pk,
            created_by=desk.caller.user,
        )
        .order_by("pk")
    }
    if len(found) != len(named):
        raise ValidationError("A file you attached is not there. Remove it and add it again.")
    if any(document.status != Document.Status.AVAILABLE for document in found.values()):
        raise ConflictError(
            "A file you attached is still being checked, or was refused. Wait a moment, then try again."
        )
    if SurveyDocumentLink.objects.filter(document__in=found).exists():
        raise ConflictError("A file you attached was already sent with another survey. Add it again.")
    return found


def _store_named(desk: _Desk, accepted: Accepted) -> SurveySubmission:
    submission = SurveySubmission.objects.create(
        assignment=desk.assignment,
        campaign=desk.campaign,
        instrument_id=desk.campaign.instrument_id,
        template_version=desk.campaign.template_version,
        beneficiary=desk.beneficiary,
        structured_answers_json=accepted.structured,
        sealed_text_answers_json={
            question_id: seal_text(desk.beneficiary.pk, text) for question_id, text in accepted.text.items()
        },
        submitted_at=desk.caller.now,
    )
    SurveyDocumentLink.objects.bulk_create(
        SurveyDocumentLink(submission=submission, question_id=question_id, document_id=uuid.UUID(document_id))
        for question_id, ids in accepted.files.items()
        for document_id in ids
    )
    return submission


def _store_anonymous(campaign: SurveyCampaign, accepted: Accepted) -> None:
    if accepted.files or (accepted.text and not campaign.allows_free_text):
        raise ConflictError("This survey asks for something an anonymous answer cannot hold.")
    SurveyAnonymousResponse.objects.create(
        campaign=campaign,
        bucket_date=campaign.closes_on,
        structured_answers_json=accepted.structured,
        scrubbed_text_answers_json={question_id: scrub(text) for question_id, text in accepted.text.items()},
    )


def submit_own_survey(
    user: AppUser, assignment_id: uuid.UUID, given: Mapping[str, object], *, expected: VersionGuard, now: datetime
) -> OwnSurvey:
    with _answering(user, assignment_id, expected, now) as desk:
        definition = definition_of(desk.campaign)
        today = timezone.localdate(now)
        accepted = accept(definition, given, today)
        desk.assignment.complete(today, now)
        before_locking(Step.DRAFT)
        SurveyDraft.objects.filter(assignment=desk.assignment).delete()
        if desk.campaign.is_anonymous:
            _store_anonymous(desk.campaign, accepted)
            record_audit_event(
                action="survey.anonymous_response.recorded",
                resource_type=CAMPAIGN,
                resource_id=str(desk.campaign.pk),
                outcome="success",
                actor_id=None,
                policy_id=RULES[Action.PORTAL_SURVEY_SUBMIT].policy_id,
                request_id=WITHHELD_REQUEST,
                ip_hash="",
            )
        else:
            _hold_files(desk, accepted.files)
            submission = _store_named(desk, accepted)
            enqueue_outbox_event("survey.submission.recorded", {"submission_id": str(submission.pk)})
            record_audit_event(
                action="survey.submission.recorded",
                resource_type=SUBMISSION,
                resource_id=str(submission.pk),
                outcome="success",
                actor_id=user.pk,
                actor_role=_role(desk.caller),
                policy_id=RULES[Action.PORTAL_SURVEY_SUBMIT].policy_id,
                metadata={"campaign_id": str(desk.campaign.pk)},
            )
        return OwnSurvey(desk.assignment, definition, {})
