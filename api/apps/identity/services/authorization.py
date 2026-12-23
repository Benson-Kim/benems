"""Bridges stored grants to the pure policy evaluator and records every refusal."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from apps.identity.domain.policy import (
    Action,
    Actor,
    AuthorizationContext,
    GrantFacts,
    PolicyDecision,
    ScopeRef,
    evaluate_policy,
)
from apps.identity.domain.roles import PRIVILEGED_ROLES, RETREAT_SCOPES, Role, ScopeType, SensitivityTier
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import PermissionDeniedError, ValidationError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger("apps.identity.authorization")


def scope_ref(scope_type: str, scope_id: uuid.UUID | None = None, ref: str = "") -> ScopeRef:
    return ScopeRef(kind=ScopeType(scope_type), scope_id=scope_id, ref=ref or "")


def check_parent_event(scope_type: str, parent_event_id: uuid.UUID | None, parent_event_ref: str) -> None:
    """A retreat scope must name its event and no other scope may. The server cannot yet confirm which
    event a retreat belongs to, so the named event is shown to clients but never widens an authorization."""
    names_parent = parent_event_id is not None or bool(parent_event_ref.strip())
    if ScopeType(scope_type) in RETREAT_SCOPES and not names_parent:
        raise ValidationError("A retreat day or session must name its event (parent_event_id or parent_event_ref).")
    if ScopeType(scope_type) not in RETREAT_SCOPES and names_parent:
        raise ValidationError("Only a retreat day or session names a parent event.")


def grant_facts(grant: RoleGrant) -> GrantFacts:
    return GrantFacts(
        role=Role(grant.role),
        scope=scope_ref(grant.scope_type, grant.scope_id, grant.scope_ref),
        include_descendants=grant.include_descendants,
        sensitivity_tier=SensitivityTier(grant.sensitivity_tier),
        has_safeguarding_grant=grant.has_safeguarding_grant,
        valid_from=grant.valid_from,
        valid_until=grant.valid_until,
        revoked=grant.revoked_at is not None,
        grant_id=grant.id,
    )


def load_actor(user: AppUser) -> Actor:
    """The user's grants as policy facts. Read in a system transaction: RLS hides other users' grants."""
    with rls_transaction(SYSTEM_CONTEXT):
        grants = tuple(grant_facts(grant) for grant in RoleGrant.objects.filter(user=user).order_by("created_at"))
    return Actor(actor_id=user.pk, member_id=user.member_id, grants=grants)


def has_privileged_role(user: AppUser, now: datetime) -> bool:
    if user.is_staff or user.is_superuser:
        return True
    return any(grant.is_live(now) and grant.role in PRIVILEGED_ROLES for grant in load_actor(user).grants)


def authorize(user: AppUser, action: Action, context: AuthorizationContext) -> PolicyDecision:
    """Evaluate the policy for ``user``; log and raise PermissionDeniedError when it refuses."""
    decision = evaluate_policy(load_actor(user), action, context)
    if not decision.allowed:
        logger.warning(
            "Authorization refused",
            extra={"actor_id": str(user.pk), "action": action.value, "policy_id": decision.policy_id},
        )
        raise PermissionDeniedError(decision.refusal, details={"policy_id": decision.policy_id})
    return decision


def acting_role(decision: PolicyDecision) -> str:
    return decision.grant.role.value if decision.grant else ""
