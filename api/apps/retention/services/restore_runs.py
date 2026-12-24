"""Bringing a restored database into service: everything closed, then every later control re-applied."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from django.db.models import F

from apps.identity.models import AppUser, Invitation, UserSession
from apps.identity.services.restore import ReplaySummary, lock_every_account, replay_restore_controls
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.audit import record_audit_event, verify_audit_chain
from apps.platform.services.durable_store import DurableStore
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import RestoreRun


@dataclass(frozen=True, slots=True)
class RestoreReport:
    run_id: uuid.UUID
    accounts_closed: int
    replay: ReplaySummary
    repeat_changes: int
    audit_events: int
    broken_audit_event: str | None
    open_accounts: int

    def as_dict(self) -> dict[str, object]:
        return {
            "passed": self.passed,
            "run_id": str(self.run_id),
            "accounts_closed": self.accounts_closed,
            "replay": self.replay.as_dict(),
            "copies_complete": self.replay.source_is_complete,
            "repeat_changes": self.repeat_changes,
            "audit_events": self.audit_events,
            "broken_audit_event": self.broken_audit_event,
            "open_accounts": self.open_accounts,
        }

    @property
    def passed(self) -> bool:
        return self.repeat_changes == 0 and self.broken_audit_event is None


def close_everything(*, now: datetime) -> RestoreRun:
    """Close every account, end every session and withdraw every unused invitation, in one step.

    The backup cannot show what changed after it was taken, so nothing it says about access is trusted.
    """
    with rls_transaction(SYSTEM_CONTEXT):
        lock_every_account()
        closed = AppUser.objects.filter(recovery_pending=False).update(
            recovery_pending=True, authorization_revision=F("authorization_revision") + 1, updated_at=now
        )
        UserSession.objects.filter(revoked_at__isnull=True).update(revoked_at=now, revoked_reason="restore")
        invitations = Invitation.objects.filter(consumed_at__isnull=True, revoked_at__isnull=True).update(
            revoked_at=now
        )
        run = RestoreRun.objects.create(started_at=now, accounts_closed=closed)
        record_audit_event(
            action="restore.close_accounts",
            resource_type="restore",
            resource_id=str(run.pk),
            outcome="success",
            actor_role="system",
            metadata={"accounts_closed": closed, "invitations_withdrawn": invitations},
        )
    return run


def run_restore_drill(
    store: DurableStore,
    *,
    now: datetime,
    resume: uuid.UUID | None = None,
    on_closed: Callable[[uuid.UUID], None] = lambda run_id: None,
) -> RestoreReport:
    """Close, replay twice and check the audit chain.

    A run closes every account unless it continues an earlier one by id, so forgetting that anything
    ran before errs on the closed side. ``on_closed`` hears the id before anything later can fail.
    """
    if resume is None:
        run = close_everything(now=now)
        on_closed(run.pk)
    else:
        with rls_transaction(SYSTEM_CONTEXT):
            found = RestoreRun.objects.filter(pk=resume).first()
        if found is None:
            raise NotFoundError("No restore run with that id is recorded in this database.")
        run = found
    replay = replay_restore_controls(now=now, store=store)
    repeat = replay_restore_controls(now=now, store=store)
    events, broken = verify_audit_chain()
    with rls_transaction(SYSTEM_CONTEXT):
        open_accounts = AppUser.objects.filter(is_active=True, recovery_pending=False).count()
    return RestoreReport(
        run_id=run.pk,
        accounts_closed=run.accounts_closed,
        replay=replay,
        repeat_changes=repeat.changes,
        audit_events=events,
        broken_audit_event=broken,
        open_accounts=open_accounts,
    )
