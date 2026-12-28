from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.documents.models import Document
from apps.identity.domain.roles import SCOPE_CHOICES, ScopeType
from apps.identity.models import AppUser
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.domain.errors import ConflictError
from apps.platform.records import ArchivableRecord, VersionedRecord, archive_state_is_consistent
from apps.surveys.domain.enums import CampaignMode, CampaignStatus, SurveyAssignmentStatus, VersionStatus
from apps.surveys.domain.limits import DRAFT_DAYS, MIN_ANONYMOUS_GROUP

MAX_CODE = 32
MAX_TITLE = 200
MAX_NOTE = 4000

_IS_ANONYMOUS = Q(mode=CampaignMode.ANONYMOUS.value)


def _known_scope(name: str) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=Q(scope_type=ScopeType.ORGANIZATION.value, scope_id__isnull=True)
        | (
            Q(scope_type__in=sorted(kind.value for kind in ScopeType if kind is not ScopeType.ORGANIZATION))
            & Q(scope_id__isnull=False)
        ),
        name=name,
    )


class ScopedRow(models.Model):
    """Belongs to the whole organization or to one registered scope."""

    scope_type = models.CharField(max_length=32, choices=SCOPE_CHOICES, default=ScopeType.ORGANIZATION.value)
    scope_id = models.UUIDField(null=True, blank=True)

    class Meta:
        abstract = True


class QuestionBankItem(ScopedRow, ArchivableRecord):
    """A question kept for use in many surveys. What it asks is in its versions, which never change."""

    name = models.CharField(max_length=MAX_TITLE)
    kind = models.CharField(max_length=32)
    latest_number = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            _known_scope("surveys_bankitem_scope_registered"),
            models.CheckConstraint(condition=filled("name") & filled("kind"), name="surveys_bankitem_named"),
            archive_state_is_consistent("surveys_bankitem_archive_state"),
        ]
        indexes = [models.Index(fields=["name", "id"], name="surveys_bankitem_by_name")]

    def __str__(self) -> str:
        return f"Question bank item {self.id}"


class QuestionBankItemVersion(models.Model):
    """One wording of a question. Append-only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(QuestionBankItem, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    question = models.JSONField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["item", "number"], name="surveys_bankversion_one_per_number"),
            models.CheckConstraint(condition=Q(number__gte=1), name="surveys_bankversion_counted"),
        ]

    def __str__(self) -> str:
        return f"Question bank item {self.item_id} version {self.number}"


class SurveyInstrument(ScopedRow, VersionedRecord):
    """A questionnaire through all its versions."""

    code = models.CharField(max_length=MAX_CODE)
    # The title of the version worked on last.
    title = models.CharField(max_length=MAX_TITLE)
    # Empty for the questionnaires the system came with.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["code"], name="surveys_instrument_unique_code"),
            models.CheckConstraint(
                condition=Q(code__regex=r"^[A-Z][A-Z0-9-]{1,31}$"), name="surveys_instrument_code_plain"
            ),
            models.CheckConstraint(condition=filled("title"), name="surveys_instrument_titled"),
            _known_scope("surveys_instrument_scope_registered"),
        ]
        indexes = [models.Index(fields=["title", "id"], name="surveys_instrument_by_title")]

    def __str__(self) -> str:
        return f"Survey instrument {self.code}"


class SurveyInstrumentVersion(models.Model):
    """One version of a questionnaire. Its definition can change only while it is a draft."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    instrument = models.ForeignKey(SurveyInstrument, on_delete=models.PROTECT, related_name="versions")
    template_version = models.PositiveIntegerField()
    status = models.CharField(max_length=16, choices=choices(VersionStatus), default=VersionStatus.DRAFT.value)
    title = models.CharField(max_length=MAX_TITLE)
    question_count = models.PositiveSmallIntegerField(default=0)
    definition = models.JSONField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    published_at = models.DateTimeField(null=True, blank=True)
    retired_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    retired_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            # Also the target of the keys that hold a campaign and its answers to one exact version.
            models.UniqueConstraint(fields=["instrument", "template_version"], name="surveys_instver_one_per_number"),
            models.UniqueConstraint(
                fields=["instrument"],
                condition=Q(status=VersionStatus.DRAFT.value),
                name="surveys_instver_one_draft",
            ),
            models.CheckConstraint(condition=Q(template_version__gte=1), name="surveys_instver_counted"),
            models.CheckConstraint(
                condition=(Q(status=VersionStatus.DRAFT.value, published_at__isnull=True, retired_at__isnull=True))
                | Q(status=VersionStatus.PUBLISHED.value, published_at__isnull=False, retired_at__isnull=True)
                | Q(status=VersionStatus.RETIRED.value, published_at__isnull=False, retired_at__isnull=False),
                name="surveys_instver_state_dated",
            ),
        ]

    def __str__(self) -> str:
        return f"Survey instrument {self.instrument_id} version {self.template_version} ({self.status})"

    def publish(self, by: AppUser, now: datetime) -> None:
        if self.status != VersionStatus.DRAFT.value:
            raise ConflictError("This version is already published.")
        self.status = VersionStatus.PUBLISHED.value
        self.published_by = by
        self.published_at = now
        self.save(update_fields=["status", "published_by", "published_at"])

    def retire(self, by: AppUser, now: datetime) -> None:
        if self.status != VersionStatus.PUBLISHED.value:
            raise ConflictError("Only a published version can be retired.")
        self.status = VersionStatus.RETIRED.value
        self.retired_by = by
        self.retired_at = now
        self.save(update_fields=["status", "retired_by", "retired_at"])


class SurveyCampaign(ScopedRow, VersionedRecord):
    """One version of a questionnaire sent to a group of graduates for a time."""

    title = models.CharField(max_length=MAX_TITLE)
    instrument = models.ForeignKey(SurveyInstrument, on_delete=models.PROTECT, related_name="campaigns")
    template_version = models.PositiveIntegerField()
    mode = models.CharField(max_length=16, choices=choices(CampaignMode))
    status = models.CharField(max_length=16, choices=choices(CampaignStatus), default=CampaignStatus.DRAFT.value)
    # Fewest people any figure given out may stand for.
    min_k_anonymity = models.PositiveSmallIntegerField(default=MIN_ANONYMOUS_GROUP)
    opens_at = models.DateTimeField(null=True, blank=True)
    # The last day answers are taken.
    closes_on = models.DateField()
    closed_at = models.DateTimeField(null=True, blank=True)
    eligible_count = models.PositiveIntegerField(default=0)
    # The number each figure named in the survey's text had when the campaign opened.
    figures = models.JSONField(default=dict, blank=True)
    # Written once, at closing. A count kept up to date would show when each answer came in.
    submitted_count = models.PositiveIntegerField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            _known_scope("surveys_campaign_scope_registered"),
            models.CheckConstraint(condition=filled("title"), name="surveys_campaign_titled"),
            models.CheckConstraint(condition=one_of("mode", CampaignMode), name="surveys_campaign_known_mode"),
            models.CheckConstraint(
                condition=Q(status=CampaignStatus.DRAFT.value, opens_at__isnull=True, closed_at__isnull=True)
                | Q(status=CampaignStatus.OPEN.value, opens_at__isnull=False, closed_at__isnull=True)
                | Q(
                    status=CampaignStatus.CLOSED.value,
                    opens_at__isnull=False,
                    closed_at__isnull=False,
                    submitted_count__isnull=False,
                ),
                name="surveys_campaign_state_dated",
            ),
            models.CheckConstraint(
                condition=Q(min_k_anonymity__gte=1) & (~_IS_ANONYMOUS | Q(min_k_anonymity__gte=MIN_ANONYMOUS_GROUP)),
                name="surveys_campaign_group_large_enough",
            ),
            models.CheckConstraint(
                condition=~_IS_ANONYMOUS
                | Q(status=CampaignStatus.DRAFT.value)
                | Q(eligible_count__gte=F("min_k_anonymity")),
                name="surveys_campaign_enough_people",
            ),
            models.CheckConstraint(
                condition=~Q(status=CampaignStatus.DRAFT.value) | Q(figures={}), name="surveys_campaign_figures_at_open"
            ),
            # Targets of the keys that hold assignments and anonymous answers to their campaign's terms.
            models.UniqueConstraint(
                fields=["id", "instrument", "template_version", "mode"], name="surveys_campaign_terms"
            ),
            models.UniqueConstraint(fields=["id", "mode", "closes_on"], name="surveys_campaign_last_day"),
        ]
        indexes = [
            models.Index(fields=["-created_at", "-id"], name="surveys_campaign_recent"),
            models.Index(fields=["status", "closes_on"], name="surveys_campaign_due"),
        ]

    def __str__(self) -> str:
        return f"Survey campaign {self.id} ({self.status})"

    @property
    def is_anonymous(self) -> bool:
        return self.mode == CampaignMode.ANONYMOUS.value

    def takes_answers(self, today: date) -> bool:
        return self.status == CampaignStatus.OPEN.value and today <= self.closes_on

    def require_draft(self) -> None:
        if self.status != CampaignStatus.DRAFT.value:
            raise ConflictError("This campaign has opened, so it can no longer change.")

    def open(self, eligible: int, figures: dict[str, str], now: datetime) -> None:
        self.require_draft()
        self.status = CampaignStatus.OPEN.value
        self.opens_at = now
        self.eligible_count = eligible
        self.figures = figures
        self.save_revision(("status", "opens_at", "eligible_count", "figures"), now)

    def close(self, submitted: int, now: datetime) -> None:
        if self.status != CampaignStatus.OPEN.value:
            raise ConflictError("Only an open campaign can be closed.")
        self.status = CampaignStatus.CLOSED.value
        self.closed_at = now
        self.submitted_count = submitted
        self.save_revision(("status", "closed_at", "submitted_count"), now)


class SurveyAssignment(VersionedRecord):
    """A campaign's survey, for one graduate to answer. In an anonymous campaign it says that they answered and
    nothing about when, so no answer can be matched to it by time."""

    campaign = models.ForeignKey(SurveyCampaign, on_delete=models.PROTECT, related_name="assignments")
    instrument = models.ForeignKey(SurveyInstrument, on_delete=models.PROTECT, related_name="+")
    template_version = models.PositiveIntegerField()
    mode = models.CharField(max_length=16, choices=choices(CampaignMode))
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="survey_assignments")
    status = models.CharField(
        max_length=16, choices=choices(SurveyAssignmentStatus), default=SurveyAssignmentStatus.ASSIGNED.value
    )
    completed_on = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["campaign", "beneficiary"], name="surveys_assignment_one_each"),
            models.UniqueConstraint(fields=["id", "campaign", "beneficiary", "mode"], name="surveys_assignment_terms"),
            models.CheckConstraint(
                condition=one_of("status", SurveyAssignmentStatus) & one_of("mode", CampaignMode),
                name="surveys_assignment_known_values",
            ),
            models.CheckConstraint(
                condition=(_IS_ANONYMOUS & Q(completed_on__isnull=True, updated_at=F("created_at")))
                | (
                    ~_IS_ANONYMOUS
                    & (
                        Q(status=SurveyAssignmentStatus.COMPLETED.value, completed_on__isnull=False)
                        | (~Q(status=SurveyAssignmentStatus.COMPLETED.value) & Q(completed_on__isnull=True))
                    )
                ),
                name="surveys_assignment_tells_no_time",
            ),
        ]
        indexes = [models.Index(fields=["beneficiary", "-created_at"], name="surveys_assignment_recent")]

    def __str__(self) -> str:
        return f"Survey assignment {self.id}"

    @property
    def is_anonymous(self) -> bool:
        return self.mode == CampaignMode.ANONYMOUS.value

    def require_open(self) -> None:
        if self.status == SurveyAssignmentStatus.COMPLETED.value:
            raise ConflictError("You have already sent this survey.")
        if self.status != SurveyAssignmentStatus.ASSIGNED.value:
            raise ConflictError("This survey is no longer yours to answer.")

    def _save_change(self, fields: tuple[str, ...], now: datetime) -> None:
        """Count a change, without saying when it was made if the campaign is anonymous."""
        self.save_revision(fields, self.updated_at if self.is_anonymous else now)

    def touch(self, now: datetime) -> None:
        self._save_change((), now)

    def complete(self, today: date, now: datetime) -> None:
        self.require_open()
        self.status = SurveyAssignmentStatus.COMPLETED.value
        self.completed_on = None if self.is_anonymous else today
        self._save_change(("status", "completed_on"), now)

    def withdraw(self, now: datetime) -> None:
        self.require_open()
        self.status = SurveyAssignmentStatus.WITHDRAWN.value
        self._save_change(("status",), now)

    def move_to(self, beneficiary: Beneficiary, now: datetime) -> None:
        self.require_open()
        self.beneficiary = beneficiary
        self._save_change(("beneficiary",), now)


class SurveyDraft(models.Model):
    """Answers someone has not sent yet. Only they can read them, and they are deleted once sent or out of date."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    assignment = models.OneToOneField(SurveyAssignment, on_delete=models.PROTECT, related_name="draft")
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="+")
    # Sealed: written and read through beneficiaries.services.sealed_text.
    sealed_answers = models.TextField()
    expires_on = models.DateField()

    class Meta:
        indexes = [models.Index(fields=["expires_on"], name="surveys_draft_expiry")]

    def __str__(self) -> str:
        return f"Survey draft {self.id}"

    @staticmethod
    def last_day(today: date, closes_on: date) -> date:
        return min(closes_on, today + timedelta(days=DRAFT_DAYS))


class SurveySubmission(models.Model):
    """The answers someone sent under their own name. Staff remarks belong in SurveyStaffNote: the graduate can
    read every column here."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    assignment = models.OneToOneField(SurveyAssignment, on_delete=models.PROTECT, related_name="submission")
    campaign = models.ForeignKey(SurveyCampaign, on_delete=models.PROTECT, related_name="submissions")
    instrument = models.ForeignKey(SurveyInstrument, on_delete=models.PROTECT, related_name="+")
    template_version = models.PositiveIntegerField()
    mode = models.CharField(max_length=16, default=CampaignMode.IDENTIFIED.value, editable=False)
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="survey_submissions")
    structured_answers_json = models.JSONField(default=dict)
    # Each text answer is sealed: written and read through beneficiaries.services.sealed_text.
    sealed_text_answers_json = models.JSONField(default=dict)
    submitted_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(mode=CampaignMode.IDENTIFIED.value), name="surveys_submission_is_identified"
            ),
        ]
        indexes = [
            models.Index(fields=["campaign", "-submitted_at", "-id"], name="surveys_submission_recent"),
            models.Index(fields=["beneficiary", "-submitted_at"], name="surveys_submission_by_person"),
        ]

    def __str__(self) -> str:
        return f"Survey submission {self.id}"


class SurveyDocumentLink(models.Model):
    """A file sent as the answer to one question. A file answers one survey only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    submission = models.ForeignKey(SurveySubmission, on_delete=models.PROTECT, related_name="files")
    question_id = models.CharField(max_length=32)
    document = models.OneToOneField(Document, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.CheckConstraint(condition=filled("question_id"), name="surveys_file_names_its_question")]

    def __str__(self) -> str:
        return f"Survey file {self.id}"


class SurveyStaffNote(models.Model):
    """A staff remark about someone's answers, in its own table so no query on the answers can return it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    submission = models.ForeignKey(SurveySubmission, on_delete=models.PROTECT, related_name="staff_notes")
    # Sealed under the graduate's own key, so erasing them erases it too.
    body = models.TextField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=filled("body"), name="surveys_note_has_text")]
        indexes = [models.Index(fields=["submission", "-created_at"], name="surveys_note_recent")]

    def __str__(self) -> str:
        return f"Survey note {self.id}"

    @property
    def beneficiary_id(self) -> uuid.UUID:
        return self.submission.beneficiary_id


class SurveyAnonymousResponse(models.Model):
    """Answers nobody can be matched to. The row points at no person, account or assignment, and its only date is
    the campaign's last day, the same for everyone."""

    # Drawn at random: an id that counts up, or holds the time, would put answers in the order they came in.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    campaign = models.ForeignKey(SurveyCampaign, on_delete=models.PROTECT, related_name="anonymous_responses")
    mode = models.CharField(max_length=16, default=CampaignMode.ANONYMOUS.value, editable=False)
    bucket_date = models.DateField()
    structured_answers_json = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=_IS_ANONYMOUS, name="surveys_anonresponse_is_anonymous"),
        ]

    def __str__(self) -> str:
        return f"Anonymous survey response {self.id}"
