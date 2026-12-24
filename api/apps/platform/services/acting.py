"""What domain services share: which scopes an account covers, elevated blocks that keep the person's
identity, and the audit entry that ends a change."""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from apps.identity.domain.policy import RULES, Action, Actor, AuthorizationContext, PolicyDecision, ScopeRef
from apps.identity.domain.roles import ORGANIZATION_SCOPE_FORBIDDEN_ROLES, Role, ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, authorize, load_actor, require_current
from apps.identity.services.locking import lock_accounts
from apps.platform.domain.errors import AuthRequiredError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction


@dataclass(frozen=True, slots=True)
class Coverage:
    """The registered scopes that live grants cover, for filtering lists in the database."""

    everything: bool
    scopes: frozenset[tuple[ScopeType, uuid.UUID]]
    # Events whose grant extends to their retreat days and sessions.
    extended_events: frozenset[uuid.UUID]

    def ids(self, kind: ScopeType) -> frozenset[uuid.UUID]:
        return frozenset(scope_id for scope_kind, scope_id in self.scopes if scope_kind == kind)

    @property
    def events(self) -> frozenset[uuid.UUID]:
        return self.ids(ScopeType.EVENT)


def coverage_of(actor: Actor, roles: frozenset[Role], now: datetime) -> Coverage:
    live = [grant for grant in actor.grants if grant.role in roles and grant.is_live(now)]
    return Coverage(
        everything=any(
            grant.scope.kind == ScopeType.ORGANIZATION and grant.role not in ORGANIZATION_SCOPE_FORBIDDEN_ROLES
            for grant in live
        ),
        scopes=frozenset(
            (grant.scope.kind, grant.scope.scope_id) for grant in live if grant.scope.scope_id is not None
        ),
        extended_events=frozenset(
            grant.scope.scope_id
            for grant in live
            if grant.include_descendants and grant.scope.kind == ScopeType.EVENT and grant.scope.scope_id is not None
        ),
    )


def coverage_for(user: AppUser, action: Action, now: datetime) -> Coverage:
    """What ``user`` covers for ``action``. Refuses someone with no live role for it at all."""
    actor = load_actor(user)
    roles = RULES[action].roles
    if not any(grant.role in roles and grant.is_live(now) for grant in actor.grants):
        authorize(user, action, AuthorizationContext(now=now))
    return coverage_of(actor, roles, now)


def event_scope(event_id: uuid.UUID | None) -> ScopeRef:
    """The scope a record of ``event_id`` needs; a record of no event belongs to the organization."""
    return ScopeRef(ScopeType.ORGANIZATION) if event_id is None else ScopeRef(ScopeType.EVENT, event_id)


@contextmanager
def elevated(user: AppUser) -> Iterator[None]:
    """A system block that still names the person, because database rules record who acted. Authorize first."""
    context = actor_context_for_user(user)
    if context is None:
        raise AuthRequiredError()
    with rls_transaction(context.as_system()):
        yield


def hold_accounts(user: AppUser, *others: uuid.UUID | None) -> dict[uuid.UUID, AppUser]:
    """Lock the person's own account, and every other account the change involves, until the transaction ends.

    Taking someone's access away then waits for this change, and a change that starts afterwards is refused.
    Call it once, after registering or renaming a scope and before locking any other row.
    """
    with rls_transaction(SYSTEM_CONTEXT):
        accounts = lock_accounts(user.pk, *others)
    require_current(user, accounts.get(user.pk))
    return accounts


def record_success(
    user: AppUser,
    decision: PolicyDecision,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    metadata: Mapping[str, Any] | None = None,
) -> None:
    """Append the audit event. It holds the chain lock until the transaction ends, so call it last."""
    record_audit_event(
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        outcome="success",
        actor_id=user.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata=metadata,
    )
