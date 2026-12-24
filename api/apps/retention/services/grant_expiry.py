"""Close grants whose end date has passed. Access already stopped at that moment; this closes the
record and ends the sessions that were opened with it."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from apps.identity.models import RoleGrant
from apps.identity.services.locking import lock_accounts
from apps.identity.services.sessions import revoke_all_sessions
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sweeps import run_each

EXPIRED = "Expired."


@dataclass(frozen=True, slots=True)
class ExpirySummary:
    users: int
    grants: int
    sessions: int
    failed: int = 0


def _close_for(user_id: uuid.UUID, now: datetime) -> tuple[int, int]:
    with rls_transaction(SYSTEM_CONTEXT):
        user = lock_accounts(user_id)[user_id]
        ended = list(
            RoleGrant.objects.select_for_update()
            .filter(user=user, revoked_at__isnull=True, valid_until__lte=now)
            .order_by("pk")
        )
        # Another run may have closed them while this one waited for the account.
        if not ended:
            return 0, 0
        for grant in ended:
            grant.close(EXPIRED, now)
        user.bump_authorization_revision()
        revoked = revoke_all_sessions(user, "grant_expired", now=now)
        for grant in ended:
            enqueue_outbox_event("identity.grant_expired", {"grant_id": str(grant.pk), "user_id": str(user.pk)})
        record_audit_event(
            action="grant.expire",
            resource_type="user",
            resource_id=str(user.pk),
            outcome="success",
            actor_role="system",
            metadata={"grant_ids": [str(grant.pk) for grant in ended], "sessions_revoked": revoked},
        )
        return len(ended), revoked


def expire_grants(*, now: datetime) -> ExpirySummary:
    """One transaction per person, so one slow account cannot hold up or undo the others."""
    with rls_transaction(SYSTEM_CONTEXT):
        due = RoleGrant.objects.filter(revoked_at__isnull=True, valid_until__lte=now)
        user_ids = sorted(set(due.values_list("user_id", flat=True)))
    closed, failed = run_each(user_ids, lambda user_id: _close_for(user_id, now))
    return ExpirySummary(
        users=sum(grants > 0 for grants, _ in closed),
        grants=sum(grants for grants, _ in closed),
        sessions=sum(sessions for _, sessions in closed),
        failed=failed,
    )
