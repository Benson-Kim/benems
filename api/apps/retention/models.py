from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError
from apps.retention import hold_keys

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
    """While one is open for a person, nothing about them may be erased. Several can stand at once, one for each
    ``hold_scope_key``."""

    class Origin(models.TextChoices):
        MANUAL = hold_keys.MANUAL, "Placed by hand"
        STATUTORY_AWARD = hold_keys.STATUTORY_AWARD, "Accounts the law says to keep"
        SAFEGUARDING = hold_keys.SAFEGUARDING, "Safeguarding"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    subject_kind = models.CharField(max_length=32)
    subject_id = models.UUIDField()
    # A keyed digest: anyone who sees the row outside this server learns nothing of the record behind it.
    hold_scope_key = models.CharField(max_length=64, default=hold_keys.manual_hold_key, editable=False)
    hold_origin = models.CharField(max_length=16, choices=Origin.choices, default=Origin.MANUAL)
    # Nobody ends the hold before this moment.
    retain_until = models.DateTimeField(null=True, blank=True)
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
                fields=["subject_kind", "subject_id", "hold_scope_key"],
                condition=Q(released_at__isnull=True),
                name="retention_hold_one_open_per_scope",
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
        BLOCKED_BY_LEGAL_HOLD = "blocked_by_legal_hold", "Blocked by a legal hold"

    OPEN = (Status.REQUESTED, Status.APPROVED, Status.RECORDED, Status.BLOCKED_BY_LEGAL_HOLD)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    subject_kind = models.CharField(max_length=32)
    subject_id = models.UUIDField()
    reason = models.TextField()
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.REQUESTED)
    # Where a legal hold stopped it. Kept once it goes on: the people behind it are then checked again.
    previous_open_status = models.CharField(max_length=16, blank=True, default="")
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
                condition=Q(status__in=["requested", "rejected"])
                | Q(status="blocked_by_legal_hold", previous_open_status="requested")
                | Q(decided_by__isnull=False),
                name="retention_erasure_decision_recorded",
            ),
            models.CheckConstraint(
                condition=Q(previous_open_status__in=["requested", "approved"])
                | (Q(previous_open_status="") & ~Q(status="blocked_by_legal_hold")),
                name="retention_erasure_block_remembers",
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
                condition=Q(status__in=["requested", "approved", "recorded", "blocked_by_legal_hold"]),
                name="retention_erasure_one_open",
            ),
        ]
        indexes = [models.Index(fields=["status", "created_at"], name="retention_erasure_queue")]

    def __str__(self) -> str:
        return f"Erasure of {self.subject_kind} {self.subject_id} ({self.status})"

    def decide(self, decider: AppUser, status: str, now: datetime) -> None:
        if self.status != self.Status.REQUESTED and not (status == self.Status.REJECTED and self._can_be_given_up):
            raise ConflictError("This erasure request has already been decided.")
        self.status = status
        self.decided_by = decider
        self.decided_at = now
        self.save(update_fields=["status", "decided_by", "decided_at"])

    @property
    def _can_be_given_up(self) -> bool:
        """A hold may outlast the trust in whoever approved the erasure, which would then stay open for ever."""
        stopped = self.status == self.Status.APPROVED and self.previous_open_status != ""
        return stopped or self.status == self.Status.BLOCKED_BY_LEGAL_HOLD

    def block(self) -> None:
        self.previous_open_status = self.status
        self.status = self.Status.BLOCKED_BY_LEGAL_HOLD
        self.save(update_fields=["status", "previous_open_status"])

    def unblock(self) -> None:
        self.status = self.previous_open_status
        self.save(update_fields=["status"])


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
