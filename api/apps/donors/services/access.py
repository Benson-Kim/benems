"""Who may work on donor records, and the one donor somebody signed in as."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import QuerySet

from apps.donors.models import DonorPartner
from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision, ScopeRef
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.authorization import acting_role, authorize, load_actor
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read

NOT_FOUND = "Donor not found."
CLOSED = "This donor's portal is closed. Contact the organization."


def authorize_staff(
    actor: AppUser,
    action: Action,
    now: datetime,
    *,
    deciding_on: uuid.UUID | None = None,
    not_by: frozenset[str] = frozenset(),
) -> PolicyDecision:
    """``deciding_on``: the donor this decides something about, which nobody who represents them may do.
    ``not_by``: the accounts that started this and so cannot also finish it."""
    return authorize(
        actor,
        action,
        AuthorizationContext(
            now=now,
            required_scope=ScopeRef(ScopeType.ORGANIZATION),
            disallow_actor_ids=not_by,
            conflicted_member_ids=frozenset() if deciding_on is None else _represented_by(actor, deciding_on, now),
        ),
    )


def open_access(donor_id: uuid.UUID, now: datetime) -> QuerySet[RoleGrant]:
    """Whoever speaks for the donor, or will. Read as the system."""
    held = RoleGrant.objects.filter(
        scope_type=ScopeType.DONOR_PARTNER.value, scope_id=donor_id, revoked_at__isnull=True
    )
    return held.exclude(valid_until__lte=now)


def _represented_by(actor: AppUser, donor_id: uuid.UUID, now: datetime) -> frozenset[str]:
    with rls_transaction(SYSTEM_CONTEXT):
        speaks_for_them = open_access(donor_id, now).filter(user=actor.pk).exists()
    return frozenset({str(actor.pk)}) if speaks_for_them else frozenset()


def find_donor(donor_id: uuid.UUID) -> DonorPartner:
    """Call inside acting_as(user), so that the database decides whether they may see it."""
    donor = DonorPartner.objects.select_related("sponsorship_policy").filter(pk=donor_id).first()
    if donor is None:
        raise NotFoundError(NOT_FOUND)
    return donor


def lock_donor(donor_id: uuid.UUID) -> DonorPartner:
    """Call in the system transaction that changes it or anything that rests on it."""
    assert_lock_rank(LockRank.GOVERNANCE_CONTAINER, "donors", names=[("donor", donor_id)])
    donor = DonorPartner.objects.select_for_update(no_key=True).filter(pk=donor_id).first()
    if donor is None:
        raise NotFoundError(NOT_FOUND)
    return donor


def own_donor(user: AppUser, now: datetime) -> DonorPartner:
    """The donor whose access is in use. Call inside acting_as(user), which leaves one grant to choose from.

    A donor's own people cannot read the row itself, which also holds what staff wrote about them."""
    held = [g for g in load_actor(user).grants if g.role == Role.DONOR_PARTNER and g.is_live(now)]
    scope = held[0].scope if held else ScopeRef(ScopeType.DONOR_PARTNER)
    authorize(user, Action.DONOR_PORTAL_VIEW, AuthorizationContext(now=now, required_scope=scope))
    if scope.scope_id is None:
        raise NotFoundError(CLOSED)
    with rls_transaction(SYSTEM_CONTEXT):
        donor = DonorPartner.objects.filter(pk=scope.scope_id, archived_at__isnull=True).first()
    if donor is None:
        raise NotFoundError(CLOSED)
    return donor


def why_no_donor_access(role: Role, scope_id: uuid.UUID) -> str | None:
    """Nobody is given access to a donor that was closed or erased. Closing one takes the same lock, so it either
    comes first or finds the access that was given."""
    if role is not Role.DONOR_PARTNER:
        return None
    with rls_transaction(SYSTEM_CONTEXT):
        donor = lock_donor(scope_id)
    return None if donor.archived_at is None else "This donor is closed, so nobody can be given access to it."


def is_closed_to(role: Role, scope_id: uuid.UUID) -> bool:
    """A closed donor's own people open nothing more of it, whatever became of their access."""
    if role is not Role.DONOR_PARTNER:
        return False
    with rls_transaction(SYSTEM_CONTEXT):
        return not DonorPartner.objects.filter(pk=scope_id, archived_at__isnull=True).exists()


def record(
    action: str, kind: str, resource_id: uuid.UUID, actor: AppUser, decision: PolicyDecision, **metadata: object
) -> None:
    guard_sensitive_read(actor_id=actor.pk, resource_type=kind, record_ids=[resource_id])
    record_audit_event(
        action=action,
        resource_type=kind,
        resource_id=str(resource_id),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata=metadata,
    )
