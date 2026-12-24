from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.beneficiaries.domain.values import choices, values_of
from apps.beneficiaries.models import Beneficiary
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.records import VersionedRecord

MAX_NOTE = 4000


ACADEMIC_YEAR = r"^[0-9]{4}(/[0-9]{4})?$"


class AcademicPeriod(StrEnum):
    TERM_1 = "Term 1"
    TERM_2 = "Term 2"
    TERM_3 = "Term 3"
    SEMESTER_1 = "Semester 1"
    SEMESTER_2 = "Semester 2"
    FULL_YEAR = "Full year"


class AcademicRecord(models.Model):
    """One version of a term's results. Append-only: a correction or withdrawal is a new row that
    supersedes the last one, so what was recorded before stays readable."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="academic_records")
    supersedes = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="superseded_by"
    )
    revision = models.PositiveIntegerField(default=1)
    academic_year = models.CharField(max_length=16)
    term = models.CharField(max_length=32)
    level = models.CharField(max_length=32)
    recorded_on = models.DateField()
    subjects_recorded = models.PositiveSmallIntegerField(default=0)
    average_grade = models.CharField(max_length=16, blank=True)
    grade_label = models.CharField(max_length=32, blank=True)
    grade_points = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    position = models.PositiveIntegerField(null=True, blank=True)
    total_in_class = models.PositiveIntegerField(null=True, blank=True)
    # Both sealed: written and read through beneficiaries.services.sealed_text.
    notes = models.TextField(blank=True)
    is_withdrawn = models.BooleanField(default=False)
    change_reason = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            # A term starts once; everything after that supersedes it.
            models.UniqueConstraint(
                fields=["beneficiary", "academic_year", "term"],
                condition=Q(supersedes__isnull=True),
                name="education_record_one_start_per_term",
            ),
            models.CheckConstraint(
                condition=Q(supersedes__isnull=True, revision=1, is_withdrawn=False)
                | (Q(supersedes__isnull=False, revision__gt=1) & ~Q(change_reason="")),
                name="education_record_revision_explained",
            ),
            models.CheckConstraint(condition=~Q(supersedes=F("id")), name="education_record_not_its_own_successor"),
            models.CheckConstraint(
                condition=Q(academic_year__regex=ACADEMIC_YEAR) & Q(term__in=values_of(AcademicPeriod)) & ~Q(level=""),
                name="education_record_term_named",
            ),
            models.CheckConstraint(
                condition=Q(position__isnull=True)
                | Q(total_in_class__isnull=True)
                | (Q(position__gte=1) & Q(position__lte=F("total_in_class"))),
                name="education_record_position_in_class",
            ),
            # Target of the key that keeps a successor on the same beneficiary and term.
            models.UniqueConstraint(
                fields=["id", "beneficiary", "academic_year", "term"], name="education_record_term_identity"
            ),
        ]
        indexes = [models.Index(fields=["beneficiary", "-created_at"], name="education_record_recent")]

    def __str__(self) -> str:
        return f"Academic record {self.id} (revision {self.revision})"


class GraduateProfile(VersionedRecord):
    """What staff know about a graduate's studies after school. Holds follow-up reasons written by staff, so
    the graduate's own account cannot read this table."""

    beneficiary = models.OneToOneField(Beneficiary, on_delete=models.PROTECT, related_name="graduate_profile")
    kcse_year = models.PositiveSmallIntegerField(null=True, blank=True)
    enrolments = models.JSONField(default=list, blank=True)
    follow_up_reason = models.CharField(max_length=500, blank=True)
    follow_up_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(kcse_year__isnull=True) | Q(kcse_year__range=(1980, 2100)),
                name="education_graduate_kcse_year",
            ),
        ]

    def __str__(self) -> str:
        return f"Graduate profile {self.id}"

    def is_blank(self) -> bool:
        return not (self.kcse_year or self.enrolments or self.follow_up_reason or self.follow_up_owner_id)


class SurveyStatus(models.TextChoices):
    ASSIGNED = "assigned", "Assigned"
    SUBMITTED = "submitted", "Submitted"


class SurveySubmission(VersionedRecord):
    """A survey assigned to a graduate and, once sent, the graduate's answers. Staff remarks belong in
    SurveyStaffNote: the graduate can read every column here."""

    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="surveys")
    instrument_id = models.CharField(max_length=32)
    instrument_version = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=16, choices=SurveyStatus.choices, default=SurveyStatus.ASSIGNED)
    assigned_on = models.DateField()
    due_on = models.DateField(null=True, blank=True)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    answers = models.JSONField(default=dict, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(status="assigned", submitted_at__isnull=True)
                | Q(status="submitted", submitted_at__isnull=False),
                name="education_survey_submission_dated",
            ),
            models.CheckConstraint(
                condition=Q(due_on__isnull=True) | Q(due_on__gte=F("assigned_on")), name="education_survey_due_after"
            ),
        ]
        indexes = [
            models.Index(fields=["beneficiary", "-created_at"], name="education_survey_recent"),
            models.Index(fields=["created_at", "id"], name="education_survey_queue"),
        ]

    def __str__(self) -> str:
        return f"Survey {self.id} ({self.status})"

    def submit(self, answers: Mapping[str, str], now: datetime) -> None:
        if self.status != SurveyStatus.ASSIGNED:
            raise ConflictError("The answers to this survey were already sent.")
        self.answers = dict(answers)
        self.status = SurveyStatus.SUBMITTED
        self.submitted_at = now
        self.save_revision(("answers", "status", "submitted_at"), now)


class SurveyStaffNote(models.Model):
    """A staff remark about a survey, in its own table so no query on the survey can return it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    survey = models.ForeignKey(SurveySubmission, on_delete=models.PROTECT, related_name="staff_notes")
    body = models.TextField(max_length=MAX_NOTE)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=~Q(body=""), name="education_survey_note_has_text")]
        indexes = [models.Index(fields=["survey", "-created_at"], name="education_survey_note_recent")]

    def __str__(self) -> str:
        return f"Survey note {self.id}"


class TranscriptStatus(models.TextChoices):
    RECEIVED = "received", "Received"
    VERIFIED = "verified", "Verified"
    RETURNED = "returned", "Returned"


class TranscriptSubmission(VersionedRecord):
    """A transcript a graduate sent in. Staff remarks belong in TranscriptStaffNote; return_reason is
    written for the graduate to read."""

    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="transcripts")
    institution = models.CharField(max_length=120)
    year = models.PositiveSmallIntegerField()
    period = models.CharField(max_length=16, choices=choices(AcademicPeriod))
    file_name = models.CharField(max_length=160)
    file_size = models.PositiveIntegerField()
    file_type = models.CharField(max_length=32)
    # The stored file, once one is attached.
    document_id = models.UUIDField(null=True, blank=True)
    uploaded_on = models.DateField()
    status = models.CharField(max_length=16, choices=TranscriptStatus.choices, default=TranscriptStatus.RECEIVED)
    return_reason = models.CharField(max_length=500, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(status="returned") & ~Q(return_reason=""))
                | (Q(status__in=["received", "verified"]) & Q(return_reason="")),
                name="education_transcript_return_explained",
            ),
            models.CheckConstraint(
                condition=Q(status="received", reviewed_by__isnull=True)
                | (~Q(status="received") & Q(reviewed_by__isnull=False)),
                name="education_transcript_review_recorded",
            ),
            models.CheckConstraint(
                condition=Q(period__in=values_of(AcademicPeriod)), name="education_transcript_known_period"
            ),
            models.UniqueConstraint(
                fields=["beneficiary", "year", "period"],
                condition=~Q(status="returned"),
                name="education_transcript_one_per_period",
            ),
        ]
        indexes = [
            models.Index(fields=["beneficiary", "-created_at"], name="education_transcript_recent"),
            models.Index(fields=["created_at", "id"], name="education_transcript_queue"),
        ]

    def __str__(self) -> str:
        return f"Transcript {self.id} ({self.status})"

    def _review(self, reviewer_id: uuid.UUID, status: TranscriptStatus, reason: str, now: datetime) -> None:
        self.status = status
        self.return_reason = reason
        self.reviewed_by_id = reviewer_id
        self.save_revision(("status", "return_reason", "reviewed_by"), now)

    def verify(self, reviewer_id: uuid.UUID, now: datetime) -> None:
        if self.status != TranscriptStatus.RECEIVED:
            raise ConflictError("This transcript has already been checked.")
        self._review(reviewer_id, TranscriptStatus.VERIFIED, "", now)

    def return_to_graduate(self, reviewer_id: uuid.UUID, reason: str, now: datetime) -> None:
        """Send it back. One accepted by mistake can still go back, which frees its period."""
        if self.status == TranscriptStatus.RETURNED:
            raise ConflictError("This transcript was already returned.")
        if not reason.strip():
            raise ValidationError("Tell the graduate why the transcript was returned.")
        self._review(reviewer_id, TranscriptStatus.RETURNED, reason.strip(), now)


class TranscriptStaffNote(models.Model):
    """A staff remark about a transcript, in its own table so no query on the transcript can return it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transcript = models.ForeignKey(TranscriptSubmission, on_delete=models.PROTECT, related_name="staff_notes")
    body = models.TextField(max_length=MAX_NOTE)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=~Q(body=""), name="education_transcript_note_has_text")]
        indexes = [models.Index(fields=["transcript", "-created_at"], name="education_transcript_note_new")]

    def __str__(self) -> str:
        return f"Transcript note {self.id}"
