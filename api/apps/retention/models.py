from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError

RELEASE_TTL = timedelta(hours=24)


class SubjectKey(models.Model):
    """The key that encrypts one person's text in records that can never be changed. Destroying it
    makes that text unreadable everywhere it was written."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    subject_kind = models.CharField(max_length=32)
    subject_id = models.UUIDField()
    sealed_key = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    destroyed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["subject_kind", "subject_id"], name="retention_subjectkey_unique"),
            models.CheckConstraint(
                condition=Q(destroyed_at__isnull=True) | Q(sealed_key=""),
                name="retention_subjectkey_gone_when_destroyed",
            ),
        ]

    def __str__(self) -> str:
        return f"Key of {self.subject_kind} {self.subject_id}"


class LegalHold(models.Model):
    """While one is open for a person, nothing about them may be erased."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    subject_kind = models.CharField(max_length=32)
    subject_id = models.UUIDField()
    reason = models.TextField()
    # Null when a restore brought the hold back from its control, which names no person.
    placed_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="legal_holds_placed"
    )
    placed_at = models.DateTimeField()
    released_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="legal_holds_released"
    )
    released_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["subject_kind", "subject_id"],
                condition=Q(released_at__isnull=True),
                name="retention_hold_one_open",
            ),
        ]

    def __str__(self) -> str:
        return f"Legal hold on {self.subject_kind} {self.subject_id}"


class ErasureRequest(models.Model):
    """Two people decide; the erasure is then recorded outside the database before anything is erased."""

    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        APPROVED = "approved", "Approved"
        RECORDED = "recorded", "Recorded"
        COMPLETED = "completed", "Completed"
        REJECTED = "rejected", "Rejected"

    OPEN = (Status.REQUESTED, Status.APPROVED, Status.RECORDED)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    subject_kind = models.CharField(max_length=32)
    subject_id = models.UUIDField()
    reason = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.REQUESTED)
    requested_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="erasures_requested")
    decided_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="erasures_decided"
    )
    control_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    decided_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["requested", "rejected"]) | Q(decided_by__isnull=False),
                name="retention_erasure_decision_recorded",
            ),
            models.CheckConstraint(
                condition=Q(status="rejected") | Q(decided_by__isnull=True) | ~Q(decided_by=F("requested_by")),
                name="retention_erasure_two_people",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=["recorded", "completed"]) | Q(control_id__isnull=False),
                name="retention_erasure_recorded_first",
            ),
            models.UniqueConstraint(
                fields=["subject_kind", "subject_id"],
                condition=Q(status__in=["requested", "approved", "recorded"]),
                name="retention_erasure_one_open",
            ),
        ]
        indexes = [models.Index(fields=["status", "created_at"], name="retention_erasure_queue")]

    def __str__(self) -> str:
        return f"Erasure of {self.subject_kind} {self.subject_id} ({self.status})"

    def decide(self, decider: AppUser, status: str, now: datetime) -> None:
        if self.status != self.Status.REQUESTED:
            raise ConflictError("This erasure request has already been decided.")
        self.status = status
        self.decided_by = decider
        self.decided_at = now
        self.save(update_fields=["status", "decided_by", "decided_at"])


class AccountRelease(models.Model):
    """Reopens a closed account. The person opening the request and the one approving it are the two
    custodians; neither is the account being released."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="releases")
    requested_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="releases_requested")
    decided_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="releases_decided"
    )
    reason = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    # The requester confirmed looking into an account closed for a reason of its own; the approver sees this.
    after_review = models.BooleanField(default=False)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(requested_by=F("user")) & (Q(decided_by__isnull=True) | ~Q(decided_by=F("user"))),
                name="retention_release_not_own_account",
            ),
            models.CheckConstraint(
                condition=~Q(status="approved") | (Q(decided_by__isnull=False) & ~Q(decided_by=F("requested_by"))),
                name="retention_release_two_custodians",
            ),
            models.UniqueConstraint(
                fields=["user"], condition=Q(status="pending"), name="retention_release_one_pending"
            ),
        ]
        indexes = [models.Index(fields=["status", "created_at"], name="retention_release_queue")]

    def __str__(self) -> str:
        return f"Release of {self.user_id} ({self.status})"

    def status_at(self, now: datetime) -> str:
        if self.status == self.Status.PENDING and self.expires_at <= now:
            return self.Status.EXPIRED.value
        return self.status


class RestoreRun(models.Model):
    """One restore of this database, recorded when it closed every account."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    started_at = models.DateTimeField()
    accounts_closed = models.PositiveIntegerField()

    def __str__(self) -> str:
        return f"Restore run {self.id}"
