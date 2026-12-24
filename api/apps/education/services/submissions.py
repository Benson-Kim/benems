"""Surveys and transcripts: what a graduate sends in, and how staff assign, check and remark on it.

A graduate works only through their own linked record. Staff remarks live in separate tables and are
returned only by the staff functions here.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.about import record_child_change
from apps.beneficiaries.services.access import (
    authorize_on,
    lineage,
    lock_beneficiary,
    lock_own_beneficiary,
    not_about,
    own_beneficiary,
    read_subject,
)
from apps.beneficiaries.services.merge_steps import move
from apps.beneficiaries.services.people import attach_accounts
from apps.education.domain.instruments import instrument, latest_instrument
from apps.education.models import (
    AcademicPeriod,
    GraduateProfile,
    SurveyStaffNote,
    SurveyStatus,
    SurveySubmission,
    TranscriptStaffNote,
    TranscriptStatus,
    TranscriptSubmission,
)
from apps.education.services.files import StoredFile, transcript_files
from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.records import VersionGuard, breaks
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.schools.services.access import acting_as, reach_for

FIRST_TRANSCRIPT_YEAR = 2000
_SURVEYS = Keyset("surveys", ("-created_at", "-id"))
_TRANSCRIPTS = Keyset("transcripts", ("-created_at", "-id"))
_SURVEY_NOTES = Keyset("survey-notes", ("-created_at", "-id"))
_TRANSCRIPT_NOTES = Keyset("transcript-notes", ("-created_at", "-id"))
NO_SURVEY = "Survey not found."
NO_TRANSCRIPT = "Transcript not found."
NO_NOTE = "Note not found."


@dataclass(frozen=True, slots=True)
class TranscriptDetails:
    institution: str
    year: int
    period: AcademicPeriod
    file: StoredFile | None = None
    document_id: uuid.UUID | None = None


def _staff_rows(actor: AppUser, action: Action, beneficiary_id: uuid.UUID | None, now: datetime) -> Q:
    """Rows about beneficiaries in the actor's schools, or about one of them, never about the actor."""
    if beneficiary_id is not None:
        return Q(beneficiary_id__in=lineage(read_subject(actor, action, beneficiary_id, now)))
    return reach_for(actor, action, now).filter("beneficiary__school_id") & not_about(actor, "beneficiary")


# Surveys: staff


def list_surveys(
    actor: AppUser,
    *,
    beneficiary_id: uuid.UUID | None = None,
    status: SurveyStatus | None = None,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[SurveySubmission]:
    with acting_as(actor):
        wanted = _staff_rows(actor, Action.SURVEY_VIEW, beneficiary_id, now or timezone.now())
        rows = SurveySubmission.objects.filter(wanted)
        if status is not None:
            rows = rows.filter(status=status)
        return cursor_page(rows, _SURVEYS, cursor=cursor, limit=limit)


def _survey_for_staff(actor: AppUser, action: Action, survey_id: uuid.UUID, now: datetime) -> SurveySubmission:
    survey = (
        SurveySubmission.objects.filter(_staff_rows(actor, Action.SURVEY_VIEW, None, now), pk=survey_id)
        .select_related("beneficiary", "beneficiary__merged_into")
        .first()
    )
    if survey is None:
        raise NotFoundError(NO_SURVEY)
    authorize_on(actor, action, survey.beneficiary, now)
    return survey


def get_survey(actor: AppUser, survey_id: uuid.UUID, *, now: datetime | None = None) -> SurveySubmission:
    with acting_as(actor):
        return _survey_for_staff(actor, Action.SURVEY_VIEW, survey_id, now or timezone.now())


def assign_survey(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    instrument_id: str,
    *,
    due_on: date | None = None,
    now: datetime | None = None,
) -> SurveySubmission:
    """Ask a graduate to answer the latest version of a questionnaire."""
    now = now or timezone.now()
    today = timezone.localdate(now)
    if due_on is not None and due_on < today:
        raise ValidationError("The due date cannot be in the past.")
    chosen = latest_instrument(instrument_id)
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.SURVEY_MANAGE, beneficiary_id, now)
        beneficiary.require_active()
        survey = SurveySubmission.objects.create(
            beneficiary=beneficiary,
            instrument_id=chosen.id,
            instrument_version=chosen.version,
            assigned_on=today,
            due_on=due_on,
            assigned_by=actor,
            created_at=now,
            updated_at=now,
        )
        enqueue_outbox_event("survey.assigned", {"survey_id": str(survey.pk)})
        record_child_change("survey.assign", "survey", survey, beneficiary, actor, decision)
    return survey


def list_survey_notes(
    actor: AppUser,
    survey_id: uuid.UUID,
    *,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[SurveyStaffNote]:
    with acting_as(actor):
        survey = _survey_for_staff(actor, Action.SURVEY_VIEW, survey_id, now or timezone.now())
        page = cursor_page(survey.staff_notes.all(), _SURVEY_NOTES, cursor=cursor, limit=limit)
        attach_accounts(page.items, "author")
        return page


def get_survey_note(
    actor: AppUser, survey_id: uuid.UUID, note_id: uuid.UUID, *, now: datetime | None = None
) -> SurveyStaffNote:
    with acting_as(actor):
        survey = _survey_for_staff(actor, Action.SURVEY_VIEW, survey_id, now or timezone.now())
        note = survey.staff_notes.filter(pk=note_id).first()
        if note is None:
            raise NotFoundError(NO_NOTE)
        attach_accounts([note], "author")
        return note


def add_survey_note(actor: AppUser, survey_id: uuid.UUID, body: str, *, now: datetime | None = None) -> SurveyStaffNote:
    now = now or timezone.now()
    with acting_as(actor):
        found = _survey_for_staff(actor, Action.SURVEY_MANAGE, survey_id, now)
        beneficiary, decision = lock_beneficiary(actor, Action.SURVEY_MANAGE, found.beneficiary_id, now)
        beneficiary.require_active()
        # Read under the lock: a merge may have moved it meanwhile.
        survey = beneficiary.surveys.filter(pk=survey_id).first()
        if survey is None:
            raise ConflictError("This survey moved to another record. Reload it and try again.")
        note = SurveyStaffNote.objects.create(survey=survey, body=body.strip(), author=actor, created_at=now)
        record_child_change("survey.note", "survey", survey, beneficiary, actor, decision, note_id=str(note.pk))
    return note


# Surveys: the graduate


def list_own_surveys(
    actor: AppUser, *, cursor: str | None = None, limit: int = 50, now: datetime | None = None
) -> CursorPage[SurveySubmission]:
    with acting_as(actor):
        own = own_beneficiary(actor, Action.PORTAL_SURVEY_SUBMIT, now or timezone.now())
        return cursor_page(own.surveys.all(), _SURVEYS, cursor=cursor, limit=limit)


def _own_survey(own: Beneficiary, survey_id: uuid.UUID) -> SurveySubmission:
    survey = own.surveys.filter(pk=survey_id).first()
    if survey is None:
        raise NotFoundError(NO_SURVEY)
    return survey


def get_own_survey(actor: AppUser, survey_id: uuid.UUID, *, now: datetime | None = None) -> SurveySubmission:
    with acting_as(actor):
        return _own_survey(own_beneficiary(actor, Action.PORTAL_SURVEY_SUBMIT, now or timezone.now()), survey_id)


def submit_own_survey(
    actor: AppUser,
    survey_id: uuid.UUID,
    expected: VersionGuard,
    answers: Mapping[str, str],
    *,
    now: datetime | None = None,
) -> SurveySubmission:
    now = now or timezone.now()
    with acting_as(actor):
        own, decision = lock_own_beneficiary(actor, Action.PORTAL_SURVEY_SUBMIT, now)
        survey = _own_survey(own, survey_id)
        expected.check(survey.version)
        survey.submit(instrument(survey.instrument_id, survey.instrument_version).accept(answers), now)
        enqueue_outbox_event("survey.submitted", {"survey_id": str(survey.pk)})
        record_child_change("survey.submit", "survey", survey, own, actor, decision)
    return survey


# Transcripts: staff


def list_transcripts(
    actor: AppUser,
    *,
    beneficiary_id: uuid.UUID | None = None,
    status: TranscriptStatus | None = None,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[TranscriptSubmission]:
    with acting_as(actor):
        wanted = _staff_rows(actor, Action.TRANSCRIPT_VIEW, beneficiary_id, now or timezone.now())
        rows = TranscriptSubmission.objects.filter(wanted)
        if status is not None:
            rows = rows.filter(status=status)
        return cursor_page(rows, _TRANSCRIPTS, cursor=cursor, limit=limit)


def _transcript_for_staff(
    actor: AppUser, action: Action, transcript_id: uuid.UUID, now: datetime
) -> TranscriptSubmission:
    transcript = (
        TranscriptSubmission.objects.filter(_staff_rows(actor, Action.TRANSCRIPT_VIEW, None, now), pk=transcript_id)
        .select_related("beneficiary", "beneficiary__merged_into")
        .first()
    )
    if transcript is None:
        raise NotFoundError(NO_TRANSCRIPT)
    authorize_on(actor, action, transcript.beneficiary, now)
    return transcript


def get_transcript(actor: AppUser, transcript_id: uuid.UUID, *, now: datetime | None = None) -> TranscriptSubmission:
    with acting_as(actor):
        return _transcript_for_staff(actor, Action.TRANSCRIPT_VIEW, transcript_id, now or timezone.now())


def _hold_transcript(
    actor: AppUser, transcript_id: uuid.UUID, now: datetime
) -> tuple[TranscriptSubmission, Beneficiary, PolicyDecision]:
    """The transcript of an active beneficiary, whom the caller then holds, for someone who may review it."""
    found = _transcript_for_staff(actor, Action.TRANSCRIPT_REVIEW, transcript_id, now)
    beneficiary, decision = lock_beneficiary(actor, Action.TRANSCRIPT_REVIEW, found.beneficiary_id, now)
    beneficiary.require_active()
    # Read under the lock: a merge or another reviewer may have changed it meanwhile.
    transcript = beneficiary.transcripts.filter(pk=transcript_id).first()
    if transcript is None:
        raise ConflictError("This transcript moved to another record. Reload it and try again.")
    return transcript, beneficiary, decision


def review_transcript(
    actor: AppUser,
    transcript_id: uuid.UUID,
    expected: VersionGuard,
    *,
    return_reason: str | None = None,
    now: datetime | None = None,
) -> TranscriptSubmission:
    """Accept a transcript, or send it back when there is a reason to. The graduate reads that reason."""
    now = now or timezone.now()
    with acting_as(actor):
        transcript, beneficiary, decision = _hold_transcript(actor, transcript_id, now)
        expected.check(transcript.version)
        if return_reason is None:
            transcript.verify(actor.pk, now)
        else:
            transcript.return_to_graduate(actor.pk, return_reason, now)
        enqueue_outbox_event("transcript.reviewed", {"transcript_id": str(transcript.pk), "status": transcript.status})
        record_child_change(f"transcript.{transcript.status}", "transcript", transcript, beneficiary, actor, decision)
    return transcript


def list_transcript_notes(
    actor: AppUser,
    transcript_id: uuid.UUID,
    *,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[TranscriptStaffNote]:
    with acting_as(actor):
        transcript = _transcript_for_staff(actor, Action.TRANSCRIPT_VIEW, transcript_id, now or timezone.now())
        page = cursor_page(transcript.staff_notes.all(), _TRANSCRIPT_NOTES, cursor=cursor, limit=limit)
        attach_accounts(page.items, "author")
        return page


def get_transcript_note(
    actor: AppUser, transcript_id: uuid.UUID, note_id: uuid.UUID, *, now: datetime | None = None
) -> TranscriptStaffNote:
    with acting_as(actor):
        transcript = _transcript_for_staff(actor, Action.TRANSCRIPT_VIEW, transcript_id, now or timezone.now())
        note = transcript.staff_notes.filter(pk=note_id).first()
        if note is None:
            raise NotFoundError(NO_NOTE)
        attach_accounts([note], "author")
        return note


def add_transcript_note(
    actor: AppUser, transcript_id: uuid.UUID, body: str, *, now: datetime | None = None
) -> TranscriptStaffNote:
    now = now or timezone.now()
    with acting_as(actor):
        transcript, beneficiary, decision = _hold_transcript(actor, transcript_id, now)
        note = TranscriptStaffNote.objects.create(
            transcript=transcript, body=body.strip(), author=actor, created_at=now
        )
        record_child_change(
            "transcript.note", "transcript", transcript, beneficiary, actor, decision, note_id=str(note.pk)
        )
    return note


# Transcripts: the graduate


def list_own_transcripts(
    actor: AppUser, *, cursor: str | None = None, limit: int = 50, now: datetime | None = None
) -> CursorPage[TranscriptSubmission]:
    with acting_as(actor):
        own = own_beneficiary(actor, Action.PORTAL_TRANSCRIPT_UPLOAD, now or timezone.now())
        return cursor_page(own.transcripts.all(), _TRANSCRIPTS, cursor=cursor, limit=limit)


def get_own_transcript(
    actor: AppUser, transcript_id: uuid.UUID, *, now: datetime | None = None
) -> TranscriptSubmission:
    with acting_as(actor):
        own = own_beneficiary(actor, Action.PORTAL_TRANSCRIPT_UPLOAD, now or timezone.now())
        transcript = own.transcripts.filter(pk=transcript_id).first()
        if transcript is None:
            raise NotFoundError(NO_TRANSCRIPT)
        return transcript


def submit_own_transcript(
    actor: AppUser, details: TranscriptDetails, *, now: datetime | None = None
) -> TranscriptSubmission:
    now = now or timezone.now()
    today = timezone.localdate(now)
    if not FIRST_TRANSCRIPT_YEAR <= details.year <= today.year:
        raise ValidationError(f"Choose a year from {FIRST_TRANSCRIPT_YEAR} to {today.year}.")
    with acting_as(actor):
        own, decision = lock_own_beneficiary(actor, Action.PORTAL_TRANSCRIPT_UPLOAD, now)
        if details.document_id is not None:
            file = transcript_files().find(actor.pk, details.document_id)
        else:
            # Only a stored upload has been checked. Development may describe a file before storage is connected.
            file = details.file if settings.DEBUG else None
        if file is None:
            raise ValidationError("Attach a file that has finished uploading.")
        try:
            with transaction.atomic():
                transcript = TranscriptSubmission.objects.create(
                    beneficiary=own,
                    institution=details.institution.strip(),
                    year=details.year,
                    period=details.period.value,
                    file_name=file.name,
                    file_size=file.size,
                    file_type=file.content_type,
                    document_id=details.document_id,
                    uploaded_on=today,
                    created_at=now,
                    updated_at=now,
                )
        except IntegrityError as error:
            if not breaks(error, "education_transcript_one_per_period"):
                raise
            raise ConflictError("You already sent a transcript for this period.") from None
        enqueue_outbox_event("transcript.submitted", {"transcript_id": str(transcript.pk)})
        record_child_change("transcript.submit", "transcript", transcript, own, actor, decision)
    return transcript


# Merging


def move_surveys(source: Beneficiary, target: Beneficiary) -> list[uuid.UUID]:
    return move(SurveySubmission.objects.filter(beneficiary=source), target)


def move_transcripts(source: Beneficiary, target: Beneficiary) -> list[uuid.UUID]:
    return move(TranscriptSubmission.objects.filter(beneficiary=source), target)


def require_no_shared_period(source: Beneficiary, target: Beneficiary) -> None:
    """One transcript counts for each period, and only a reviewer can say which of two it is."""
    kept = target.transcripts.exclude(status=TranscriptStatus.RETURNED).values_list("year", "period")
    offered = source.transcripts.exclude(status=TranscriptStatus.RETURNED).values_list("year", "period")
    shared = sorted(set(kept) & set(offered))
    if shared:
        year, period = shared[0]
        raise ConflictError(f"Both records have a transcript for {period} {year}. Return one of them before merging.")


def move_graduate_profile(source: Beneficiary, target: Beneficiary) -> list[uuid.UUID]:
    """The filled profile is kept. A blank one says nothing, so the kept record's gives way to the duplicate's."""
    profile = GraduateProfile.objects.filter(beneficiary=source).first()
    kept = GraduateProfile.objects.filter(beneficiary=target).first()
    if profile is None or (kept is not None and profile.is_blank()):
        return []
    if kept is not None:
        kept.delete()
    return move(GraduateProfile.objects.filter(beneficiary=source), target)


def require_one_graduate_profile(source: Beneficiary, target: Beneficiary) -> None:
    profiles = GraduateProfile.objects.filter(beneficiary__in=(source, target))
    if sum(not profile.is_blank() for profile in profiles) > 1:
        raise ConflictError(
            "Both records have a graduate profile. Copy what matters to the record you keep, then clear the "
            "duplicate's profile before merging."
        )
