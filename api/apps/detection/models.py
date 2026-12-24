from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class ReadBudget(models.Model):
    """One row per person. Writing it first in every guarded read makes that person's reads take turns.

    There is no foreign key to the account: a key check would lock the account row, which an
    idempotent write already holds for the rest of its transaction.
    """

    class Window(models.TextChoices):
        HOUR = "hour", "Hour"
        DAY = "day", "Day"

    actor_id = models.UUIDField(primary_key=True)
    last_read_at = models.DateTimeField()
    # Set when a limit is passed. A session reads again only after an identity check later than this.
    blocked_at = models.DateTimeField(null=True, blank=True)
    blocked_window = models.CharField(max_length=8, choices=Window.choices, blank=True)
    # A window restarts only when it was the one passed, so checks each hour cannot stretch the daily limit.
    hour_restarted_at = models.DateTimeField(null=True, blank=True)
    day_restarted_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"Read budget of {self.actor_id}"

    def counted_since(self, window: str, window_start: datetime) -> datetime:
        restarted_at = self.hour_restarted_at if window == self.Window.HOUR else self.day_restarted_at
        return max(window_start, restarted_at) if restarted_at else window_start

    def block(self, windows: Sequence[str], at: datetime) -> bool:
        """Record a passed limit; False when a later one is already recorded."""
        if self.blocked_at is not None and self.blocked_at >= at:
            return False
        self.blocked_at = at
        self.blocked_window = windows[-1]
        if self.Window.HOUR in windows:
            self.hour_restarted_at = at
        if self.Window.DAY in windows:
            self.day_restarted_at = at
        self.save(update_fields=["blocked_at", "blocked_window", "hour_restarted_at", "day_restarted_at"])
        return True


class ReadMark(models.Model):
    """When a person last read one sensitive record, so a window counts distinct records, not requests."""

    actor_id = models.UUIDField()
    record_id = models.UUIDField()
    last_read_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["actor_id", "record_id"], name="detection_readmark_unique"),
        ]
        indexes = [models.Index(fields=["actor_id", "last_read_at"], name="detection_readmark_window")]

    def __str__(self) -> str:
        return f"{self.actor_id} read {self.record_id}"


class TrapRecord(models.Model):
    """An identifier that belongs to no real record. Only its keyed digest is stored, so neither staff
    nor a copy of the database can tell which identifier it is."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    digest = models.CharField(max_length=64, unique=True)
    placement = models.CharField(max_length=200)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    retired_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"Trap {self.id}"


class TrapHit(models.Model):
    """A signed-in request that named a trap, stored before the answer is sent. While one is open the
    person is refused, even if closing the account has not finished yet."""

    class Response(models.TextChoices):
        HOLD_ACCOUNT = "hold_account", "Hold the account"
        END_SESSION = "end_session", "End the session"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    trap = models.ForeignKey(TrapRecord, on_delete=models.PROTECT, related_name="hits")
    user_id = models.UUIDField()
    session_key_hash = models.CharField(max_length=64)
    response = models.CharField(max_length=16, choices=Response.choices)
    request_id = models.CharField(max_length=64, blank=True)
    occurred_at = models.DateTimeField()
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["user_id"], condition=Q(handled_at__isnull=True), name="detection_traphit_open"),
        ]

    def __str__(self) -> str:
        return f"Trap hit {self.id} ({self.response})"


class AuditSeal(models.Model):
    """A signed batch of audit events. The signed bytes are stored before they are shipped, so a retry
    after a crash sends exactly the same object."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Goes up by one after a restore, when the database restarts from an older point than the shipped batches.
    lineage = models.PositiveIntegerField()
    batch_number = models.PositiveBigIntegerField()
    first_sequence = models.BigIntegerField()
    last_sequence = models.BigIntegerField()
    last_event_hash = models.CharField(max_length=64)
    manifest_sha256 = models.CharField(max_length=64, unique=True)
    envelope = models.TextField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    shipped_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["batch_number"], name="detection_seal_unique_batch"),
            models.UniqueConstraint(fields=["first_sequence"], name="detection_seal_unique_start"),
            models.CheckConstraint(
                condition=Q(last_sequence__gte=F("first_sequence")), name="detection_seal_sequence_order"
            ),
        ]

    def __str__(self) -> str:
        return f"Audit batch {self.lineage}/{self.batch_number}"
