"""Rolling one-hour and 24-hour budgets of distinct sensitive records per person.

Marks are written in the reader's own transaction, so they commit exactly when the records are
returned. Passing a limit raises, which rolls those marks back; the block itself is recorded by
record_block() after that transaction has ended.
"""

from __future__ import annotations

import uuid
from contextvars import ContextVar
from datetime import datetime

from django.conf import settings
from django.utils import timezone

from apps.detection.domain.errors import AccessBudgetExceededError
from apps.detection.domain.limits import WINDOWS, ReadLimits, limits_for
from apps.detection.models import ReadBudget, ReadMark
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_actor
from apps.identity.services.sessions import find_session
from apps.platform.domain.errors import ValidationError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import SensitiveRead

# The browser session making the current request; empty outside one.
current_session_key: ContextVar[str] = ContextVar("current_session_key", default="")
# Records whose id is not a UUID are marked by one derived from their type and id.
_OTHER_IDS = uuid.UUID("6f0f5d53-2f52-4a43-9d0c-0c4a7f0f9b11")


def _limits(actor_id: uuid.UUID, now: datetime) -> ReadLimits:
    grants = load_actor(AppUser.objects.get(pk=actor_id)).grants
    return limits_for({grant.role.value for grant in grants if grant.is_live(now)}, settings.SENSITIVE_READ_LIMITS)


def _verified_since(actor_id: uuid.UUID, blocked_at: datetime) -> bool:
    """Only the session making this request counts: another session's check says nothing about this one."""
    session_key = current_session_key.get()
    session = find_session(session_key) if session_key else None
    return (
        session is not None
        and session.user_id == actor_id
        and session.mfa_verified_at is not None
        and session.mfa_verified_at > blocked_at
    )


def _lock_budget(actor_id: uuid.UUID, now: datetime) -> ReadBudget:
    assert_lock_rank(LockRank.AUDIT_CHAIN, "read budget", names=[("read budget", actor_id)])
    ReadBudget.objects.bulk_create(
        [ReadBudget(actor_id=actor_id, last_read_at=now)],
        update_conflicts=True,
        unique_fields=["actor_id"],
        update_fields=["last_read_at"],
    )
    return ReadBudget.objects.get(actor_id=actor_id)


def _mark_id(resource_type: str, record_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(record_id)
    except ValueError:
        return uuid.uuid5(_OTHER_IDS, f"{resource_type}:{record_id}")


def guard_reads(read: SensitiveRead) -> None:
    """Count these records against the person's budget, or refuse the whole response.

    Call it before recording any audit event: this waits for the person's other reads, and waiting
    while holding the audit chain lock would stall every other writer.
    """
    actor_id = read.actor_id
    distinct = sorted({_mark_id(read.resource_type, record_id) for record_id in read.record_ids})
    if not distinct:
        return
    with rls_transaction(SYSTEM_CONTEXT):
        budget = _lock_budget(actor_id, timezone.now())
        # Read again: the lock may have waited for another request, whose marks must not be later than ours.
        now = timezone.now()
        limits = _limits(actor_id, now)
        if budget.blocked_at is not None and not _verified_since(actor_id, budget.blocked_at):
            window = budget.blocked_window
            raise AccessBudgetExceededError(
                actor_id=actor_id, windows=[window], limit=limits.for_window(window), exceeded_at=None
            )
        if len(distinct) > limits.hour:
            raise ValidationError("This request asks for too many sensitive records at once.")
        # One id can stand for a file about many people. The others are marked by position, so opening the same
        # file again costs nothing. A file above the hourly limit was approved as a whole, so it uses up that
        # limit instead of being refused for ever.
        others = range(min(read.records, limits.hour) - len(distinct))
        distinct += [uuid.uuid5(_OTHER_IDS, f"{read.resource_type}:{read.record_ids[0]}:{n}") for n in others]
        ReadMark.objects.filter(actor_id=actor_id, last_read_at__lte=now - max(WINDOWS.values())).delete()
        ReadMark.objects.bulk_create(
            [ReadMark(actor_id=actor_id, record_id=record_id, last_read_at=now) for record_id in distinct],
            update_conflicts=True,
            unique_fields=["actor_id", "record_id"],
            update_fields=["last_read_at"],
        )
        marks = ReadMark.objects.filter(actor_id=actor_id)
        passed = [
            window
            for window, length in WINDOWS.items()
            if marks.filter(last_read_at__gt=budget.counted_since(window, now - length)).count()
            > limits.for_window(window)
        ]
        if passed:
            raise AccessBudgetExceededError(
                actor_id=actor_id, windows=passed, limit=limits.for_window(passed[-1]), exceeded_at=now
            )


def record_block(error: AccessBudgetExceededError) -> None:
    """Persist the refusal. Call after the refused request's transaction has rolled back."""
    if error.exceeded_at is None:
        return
    with rls_transaction(SYSTEM_CONTEXT):
        budget = _lock_budget(error.actor_id, error.exceeded_at)
        if not budget.block(error.windows, error.exceeded_at):
            return
        facts = {"window": error.windows[-1], "limit": error.limit}
        enqueue_outbox_event("detection.read_budget_exceeded", {"user_id": str(error.actor_id), **facts})
        record_audit_event(
            action="detection.read_budget_exceeded",
            resource_type="user",
            resource_id=str(error.actor_id),
            outcome="denied",
            actor_id=error.actor_id,
            metadata=facts,
        )


def require_fresh_check(actor_id: uuid.UUID, now: datetime) -> None:
    """Stop this person's sensitive reading until they prove who they are again."""
    with rls_transaction(SYSTEM_CONTEXT):
        _lock_budget(actor_id, now).block([ReadBudget.Window.HOUR], now)
