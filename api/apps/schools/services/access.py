"""Which schools a person's grants reach, and the transaction their queries run in."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Q

from apps.identity.domain.policy import (
    RULES,
    Action,
    AuthorizationContext,
    ScopeRef,
    evaluate_policy,
)
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize, load_actor, load_whole_actor
from apps.identity.services.compartments import bound_compartment
from apps.platform.services.rls import rls_transaction


@contextmanager
def acting_as(user: AppUser) -> Iterator[None]:
    """Run the block as ``user`` under one of their grants, so row-level security applies to every query in it."""
    with bound_compartment(user) as ctx, rls_transaction(ctx):
        yield


@dataclass(frozen=True, slots=True)
class Reach:
    """The schools some action covers. ``everywhere`` means organization-wide access."""

    everywhere: bool
    school_ids: frozenset[uuid.UUID]

    def filter(self, field: str) -> Q:
        return Q() if self.everywhere else Q(**{f"{field}__in": self.school_ids})

    def covers(self, school_id: uuid.UUID) -> bool:
        return self.everywhere or school_id in self.school_ids


def reach_of(user: AppUser, roles: frozenset[Role], now: datetime) -> Reach:
    """The schools ``user``'s live grants in ``roles`` cover; empty when there are none."""
    live = [g for g in load_actor(user).grants if g.is_live(now) and g.role in roles]
    organization = ScopeRef(ScopeType.ORGANIZATION)
    return Reach(
        everywhere=any(g.covers(organization, ()) for g in live),
        school_ids=frozenset(
            g.scope.scope_id for g in live if g.scope.kind == ScopeType.SCHOOL and g.scope.scope_id is not None
        ),
    )


def reach_for(user: AppUser, action: Action, now: datetime) -> Reach:
    """The schools ``action`` covers for ``user``. Refuses when it covers none at all."""
    reach = reach_of(user, RULES[action].roles, now)
    if not reach.everywhere and not reach.school_ids:
        authorize(user, action, AuthorizationContext(now=now))
    return reach


def school_scope(school_id: uuid.UUID) -> ScopeRef:
    return ScopeRef(ScopeType.SCHOOL, school_id)


def whole_actor_may(user: AppUser, action: Action, school_id: uuid.UUID, now: datetime) -> bool:
    """For someone other than the person acting, by everything they hold."""
    context = AuthorizationContext(now=now, required_scope=school_scope(school_id))
    return evaluate_policy(load_whole_actor(user), action, context).allowed
