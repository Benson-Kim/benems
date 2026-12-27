"""Bridges stored grants to the pure policy evaluator and records every refusal."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import replace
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
from apps.identity.domain.roles import PRIVILEGED_ROLES, Role, ScopeType, SensitivityTier
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import AuthRequiredError, PermissionDeniedError
from apps.platform.services.rls import SYSTEM_CONTEXT, current_active_grant_id, rls_transaction

logger = logging.getLogger("apps.identity.authorization")

# Whose authority counts is the caller's choice: authorize, authorize_whole_actor or authorize_at_terminal.
PolicyCheck = Callable[[AppUser, Action, AuthorizationContext], PolicyDecision]


def scope_ref(scope_type: str, scope_id: uuid.UUID | None = None, ref: str = "") -> ScopeRef:
    return ScopeRef(kind=ScopeType(scope_type), scope_id=scope_id, ref=ref or "")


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
        is_resource_pinned=grant.is_resource_pinned,
    )


def require_current(user: AppUser, stored: AppUser | None) -> AppUser:
    """``stored``, the account as the database has it, if ``user`` may still act: it is usable and its
    authority has not changed since ``user`` was loaded."""
    if (
        stored is None
        or stored.access_refusal() is not None
        or stored.authorization_revision != user.authorization_revision
    ):
        raise AuthRequiredError("Your session has ended. Sign in again.")
    return stored


def _grants_of(user: AppUser) -> tuple[GrantFacts, ...]:
    # Row-level security hides other people's grants from everyone but the system.
    with rls_transaction(SYSTEM_CONTEXT):
        return tuple(grant_facts(grant) for grant in RoleGrant.objects.filter(user=user).order_by("created_at"))


def load_whole_actor(user: AppUser) -> Actor:
    """Every grant of someone whose authority is being checked, such as the person behind an offer or a request.
    Never for the person who is acting: they have only the grant they act under."""
    with rls_transaction(SYSTEM_CONTEXT):
        stored = require_current(user, AppUser.objects.filter(pk=user.pk).first())
        return Actor(actor_id=stored.pk, member_id=stored.member_id, grants=_grants_of(stored))


def load_actor(user: AppUser, *, active_grant_id: uuid.UUID | None = None) -> Actor:
    """The person acting, as policy facts, for an account that may still act.

    Only the grant being acted under counts: ``active_grant_id``, or the one bound to this request or call. With
    none bound, or one that is not theirs, they have no authority at all."""
    active = active_grant_id or current_active_grant_id.get()
    whole = load_whole_actor(user)
    return replace(whole, grants=tuple(grant for grant in whole.grants if active and grant.grant_id == active))


def has_privileged_role(user: AppUser, now: datetime) -> bool:
    if user.is_staff or user.is_superuser:
        return True
    return any(grant.is_live(now) and grant.role in PRIVILEGED_ROLES for grant in _grants_of(user))


def authorize(user: AppUser, action: Action, context: AuthorizationContext) -> PolicyDecision:
    """Evaluate the policy for ``user``, who is acting; log and raise PermissionDeniedError when it refuses."""
    return _decide(user, load_actor(user), action, context)


def authorize_whole_actor(user: AppUser, action: Action, context: AuthorizationContext) -> PolicyDecision:
    """authorize() for someone other than the person acting, by everything they hold."""
    return _decide(user, load_whole_actor(user), action, context)


def authorize_at_terminal(user: AppUser, action: Action, context: AuthorizationContext) -> PolicyDecision:
    """authorize() for someone who has just proved who they are at the server's own terminal. A restore closes
    every account, so a closed one may act here. Never for a request that came over the network."""
    with rls_transaction(SYSTEM_CONTEXT):
        stored = AppUser.objects.filter(pk=user.pk, is_active=True, deactivated_at__isnull=True).first()
        if stored is None:
            raise AuthRequiredError("This account is disabled.")
        actor = Actor(actor_id=stored.pk, member_id=stored.member_id, grants=_grants_of(stored))
    return _decide(user, actor, action, context)


def _decide(user: AppUser, actor: Actor, action: Action, context: AuthorizationContext) -> PolicyDecision:
    decision = evaluate_policy(actor, action, context)
    if not decision.allowed:
        logger.warning(
            "Authorization refused",
            extra={"actor_id": str(user.pk), "action": action.value, "policy_id": decision.policy_id},
        )
        raise PermissionDeniedError(decision.refusal, details={"policy_id": decision.policy_id})
    return decision


def acting_role(decision: PolicyDecision) -> str:
    return decision.grant.role.value if decision.grant else ""
