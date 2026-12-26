"""What staff see of answers sent under a name, and what they remark on them.

Staff authority follows the graduate's school, as it does for every other record about them, and never covers the
person's own answers.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Q, QuerySet

from apps.beneficiaries.services.access import authorize_on, not_about
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import ValidationError
from apps.platform.domain.text import has_hidden_characters
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.personal_data import ERASED_TEXT
from apps.retention.services.subject_keys import SubjectTextSealer
from apps.schools.services.access import reach_for
from apps.surveys.domain.definition import Definition
from apps.surveys.models import MAX_NOTE, SurveyDocumentLink, SurveyStaffNote, SurveySubmission
from apps.surveys.services.campaigns import definition_of
from apps.surveys.services.context import Caller, find, reading, writing

SUBMISSION = "survey_submission"
_WHAT = "Survey answers"
_NEWEST = Keyset("survey-submissions", ("-submitted_at", "-id"))
_NOTES = Keyset("survey-submission-notes", ("-created_at", "-id"))


@dataclass(frozen=True, slots=True)
class Submission:
    row: SurveySubmission
    definition: Definition
    text: dict[str, str]
    files: list[SurveyDocumentLink]


def _rows(caller: Caller, action: Action = Action.SURVEY_VIEW) -> QuerySet[SurveySubmission]:
    wanted: Q = reach_for(caller.user, action, caller.now).filter("beneficiary__school_id")
    # Without the campaign: joining one of another school would hide the answers with it.
    return SurveySubmission.objects.filter(wanted, not_about(caller.user, "beneficiary")).select_related(
        "beneficiary", "beneficiary__merged_into"
    )


def unsealed(rows: list[SurveySubmission]) -> list[dict[str, str]]:
    """The answers in their own words, for each submission in turn."""
    sealed = [(row.beneficiary_id, token) for row in rows for token in row.sealed_text_answers_json.values()]
    texts = iter(SubjectTextSealer().unseal_each(SUBJECT_KIND, sealed))
    return [{name: next(texts) or ERASED_TEXT for name in row.sealed_text_answers_json} for row in rows]


def list_submissions(
    user: AppUser, campaign_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> CursorPage[SurveySubmission]:
    """Who has answered, without what they said."""
    with reading(user, now) as caller:
        return cursor_page(_rows(caller).filter(campaign_id=campaign_id), _NEWEST, cursor=cursor, limit=limit)


def get_submission(user: AppUser, submission_id: uuid.UUID, *, now: datetime) -> Submission:
    with reading(user, now) as caller:
        row = find(_rows(caller), submission_id, _WHAT)
        authorize_on(user, Action.SURVEY_VIEW, row.beneficiary, now)
        files = list(row.files.select_related("document").order_by("question_id", "id"))
        with caller.elevated():
            definition = definition_of(row.campaign)
        return Submission(row, definition, unsealed([row])[0], files)


def list_notes(
    user: AppUser, submission_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> CursorPage[SurveyStaffNote]:
    with reading(user, now) as caller:
        row = find(_rows(caller), submission_id, _WHAT)
        return cursor_page(row.staff_notes.all(), _NOTES, cursor=cursor, limit=limit)


def get_note(user: AppUser, submission_id: uuid.UUID, note_id: uuid.UUID, *, now: datetime) -> SurveyStaffNote:
    with reading(user, now) as caller:
        return find(find(_rows(caller), submission_id, _WHAT).staff_notes.all(), note_id, "Note")


def add_note(user: AppUser, submission_id: uuid.UUID, body: str, *, now: datetime) -> SurveyStaffNote:
    body = body.strip()
    if not body or len(body) > MAX_NOTE or has_hidden_characters(body):
        raise ValidationError(f"Write a remark of up to {MAX_NOTE} characters.")
    with writing(user, now) as caller:
        row = find(_rows(caller), submission_id, _WHAT)
        decision = authorize_on(user, Action.SURVEY_MANAGE, row.beneficiary, now)
        note = SurveyStaffNote.objects.create(submission=row, body=body, author=user, created_at=now)
        caller.finish(decision, "survey.submission.note", SUBMISSION, row.pk)
        return note
