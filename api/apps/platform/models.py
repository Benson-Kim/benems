from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Self

from django.db import models
from django.utils import timezone

NIL_UUID = uuid.UUID(int=0)


class AuditEvent(models.Model):
    """Append-only, hash-chained audit record. The database rejects UPDATE and DELETE with a trigger."""

    class Outcome(models.TextChoices):
        SUCCESS = "success", "Success"
        DENIED = "denied", "Denied"
        ERROR = "error", "Error"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor_id = models.UUIDField(null=True, blank=True)
    actor_role = models.CharField(max_length=64, blank=True)
    action = models.CharField(max_length=128)
    resource_type = models.CharField(max_length=64)
    resource_id = models.CharField(max_length=128, blank=True)
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    policy_id = models.CharField(max_length=128, blank=True)
    request_id = models.CharField(max_length=64, blank=True)
    ip_hash = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    # Position in the chain, assigned under the chain lock. The head is found by sequence, never by
    # time, so a server whose clock runs behind cannot break the chain.
    sequence = models.BigIntegerField(null=True, unique=True, editable=False)
    # Unique: an event can have only one successor, so the database refuses a forked chain.
    prev_hash = models.CharField(max_length=64, unique=True)
    event_hash = models.CharField(max_length=64, unique=True)

    class Meta:
        indexes = [
            models.Index(fields=["created_at"], name="platform_audit_created_idx"),
            models.Index(fields=["resource_type", "resource_id"], name="platform_audit_resource_idx"),
            models.Index(fields=["actor_id", "created_at"], name="platform_audit_actor_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.action} {self.resource_type}:{self.resource_id} ({self.outcome})"


class IdempotencyRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor_id = models.UUIDField(null=True, blank=True)
    # The access the first request had. A retry under another grant, or after the account's access changed, is
    # refused: the answer never reaches further than the access that earned it, and nothing is done twice.
    active_grant_id = models.UUIDField(null=True, blank=True)
    authorization_revision = models.PositiveIntegerField(default=1)
    key = models.CharField(max_length=128)
    method = models.CharField(max_length=10)
    path = models.CharField(max_length=255)
    request_hash = models.CharField(max_length=64)
    status_code = models.PositiveSmallIntegerField()
    response_body = models.JSONField(default=dict, blank=True)
    etag = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor_id", "key", "method", "path"],
                condition=models.Q(actor_id__isnull=False),
                name="platform_idempotency_unique_key",
            ),
            models.UniqueConstraint(
                fields=["key", "method", "path"],
                condition=models.Q(actor_id__isnull=True),
                name="platform_idempotency_unique_system_key",
            ),
        ]
        indexes = [models.Index(fields=["expires_at"], name="platform_idem_expires_idx")]

    def __str__(self) -> str:
        return f"{self.method} {self.path} [{self.key}]"


SEALED_OUTBOX_FIELD = "sealed_token"
# Needed only to deliver a message. What stays of a finished one are the ids it is about.
DELIVERY_FIELDS = frozenset({SEALED_OUTBOX_FIELD, "email"})


class OutboxMessage(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        CLOSED = "closed", "Closed without sending"
        UNKNOWN = "unknown", "Sent, with no answer"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_type = models.CharField(max_length=128)
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    available_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status="pending") | ~models.Q(payload__has_any_keys=sorted(DELIVERY_FIELDS)),
                name="platform_outbox_delivery_only_while_pending",
            ),
        ]
        # The kind comes first: most kinds are never mailed, and those rows stay pending.
        indexes = [models.Index(fields=["event_type", "status", "available_at"], name="platform_outbox_kind_idx")]

    def __str__(self) -> str:
        return f"{self.event_type} ({self.status})"

    def _finish(self, status: Status) -> None:
        self.status = status
        self.payload = {key: value for key, value in self.payload.items() if key not in DELIVERY_FIELDS}
        self.save(update_fields=["status", "attempts", "sent_at", "payload"])

    def hand_over(self) -> None:
        """Written before the message leaves. If this process stops before the answer, the row already says that
        nobody knows, and no later run sends it again."""
        self.attempts += 1
        self._finish(self.Status.UNKNOWN)

    def mark_sent(self, now: datetime) -> None:
        self.sent_at = now
        self._finish(self.Status.SENT)

    def mark_failed(self) -> None:
        self._finish(self.Status.FAILED)

    def close(self) -> None:
        self._finish(self.Status.CLOSED)

    def try_again(self, at: datetime, payload: dict[str, Any]) -> None:
        self.status = self.Status.PENDING
        self.available_at = at
        self.payload = payload
        self.save(update_fields=["status", "attempts", "available_at", "payload"])


class RateLimitBucket(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bucket_key = models.CharField(max_length=255, unique=True)
    window_start = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        indexes = [models.Index(fields=["window_start"], name="platform_ratelimit_window_idx")]

    def __str__(self) -> str:
        return self.bucket_key


class RestoreTombstoneQuerySet(models.QuerySet["RestoreTombstone"]):
    def in_causal_order(self) -> Self:
        """As they happened. Controls of one moment go in the order they can only have been made in: a hold is
        placed before it is released, and an erasure waits for both."""
        priority = models.Case(
            models.When(control_type__in=["legal_hold_placed", "account_held"], then=0),
            models.When(control_type__in=["legal_hold_released", "account_released"], then=2),
            models.When(control_type="subject_erased", then=3),
            default=1,
            output_field=models.IntegerField(),
        )
        return self.annotate(control_priority=priority).order_by("applied_at", "control_priority", "id")


class RestoreTombstone(models.Model):
    """A security control applied after the last backup; replayed after a restore so it cannot be undone.

    The database refuses to delete one, or to change anything but ``replayed_at``."""

    class ControlType(models.TextChoices):
        USER_DEACTIVATED = "user_deactivated", "User deactivated"
        GRANT_REVOKED = "grant_revoked", "Grant revoked"
        SESSION_REVOKED = "session_revoked", "Session revoked"
        MFA_RESET = "mfa_reset", "MFA reset"
        INVITATION_REVOKED = "invitation_revoked", "Invitation revoked"
        AUTHENTICATOR_REMOVED = "authenticator_removed", "Authenticator removed"
        ACCOUNT_HELD = "account_held", "Account held"
        ACCOUNT_RELEASED = "account_released", "Account released"
        LEGAL_HOLD_PLACED = "legal_hold_placed", "Legal hold placed"
        LEGAL_HOLD_RELEASED = "legal_hold_released", "Legal hold released"
        SUBJECT_ERASED = "subject_erased", "Personal data erased"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    control_type = models.CharField(max_length=32, choices=ControlType.choices)
    target_id = models.UUIDField()
    # What target_id names, for controls that apply to more than one kind of record.
    target_kind = models.CharField(max_length=32, blank=True)
    reason = models.CharField(max_length=255, blank=True)
    # Digests and codes the replay needs. Copied outside the database, so never anything readable.
    details = models.JSONField(default=list, blank=True)
    applied_at = models.DateTimeField(default=timezone.now)
    replayed_at = models.DateTimeField(null=True, blank=True)
    # When a copy reached the store outside this database; without one a restore can lose the control.
    exported_at = models.DateTimeField(null=True, blank=True)

    objects = RestoreTombstoneQuerySet.as_manager()

    class Meta:
        indexes = [
            models.Index(fields=["control_type", "target_id"], name="platform_tombstone_target_idx"),
            models.Index(
                fields=["applied_at"],
                condition=models.Q(exported_at__isnull=True),
                name="platform_tombstone_unexported",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.control_type} {self.target_id}"
