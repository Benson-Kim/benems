"""Which rows a person may take out, decided once per scope from grants loaded once."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime

from apps.exports.domain.datasets import CLEARANCE, Dataset, Reach, RowScope, Sensitivity
from apps.identity.domain.policy import (
    RULES,
    Action,
    AuthorizationContext,
    PolicyDecision,
    ScopeRef,
    evaluate_policy,
)
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_actor
from apps.identity.services.scopes import parent_events
from apps.platform.domain.errors import PermissionDeniedError


class Coverage:
    """One person's authority over a dataset at one sensitivity.

    Permission to export or approve never stands in for permission to read, so both must cover a scope.
    """

    def __init__(
        self,
        person: AppUser,
        action: Action,
        dataset: Dataset,
        sensitivity: Sensitivity,
        now: datetime,
        *,
        not_by: frozenset[str] = frozenset(),
    ) -> None:
        self._actor = load_actor(person)
        self._actions = (action, dataset.read_action)
        self._tier = CLEARANCE[sensitivity]
        self._now = now
        self._not_by = not_by
        self._decided: dict[RowScope, PolicyDecision] = {}

    def _decide(self, scope: RowScope, ancestors: tuple[ScopeRef, ...]) -> PolicyDecision:
        context = AuthorizationContext(
            now=self._now,
            required_scope=ScopeRef(scope.scope_type, scope.scope_id),
            scope_ancestors=ancestors,
            disallow_actor_ids=self._not_by,
            sensitivity=self._tier,
        )
        decisions = [evaluate_policy(self._actor, action, context) for action in self._actions]
        return next((decision for decision in decisions if not decision.allowed), decisions[0])

    def decide(self, scopes: Iterable[RowScope]) -> dict[RowScope, PolicyDecision]:
        new = {scope for scope in scopes if scope not in self._decided}
        parents = parent_events(scope.scope_id for scope in new)
        for scope in new:
            parent = parents.get(scope.scope_id) if scope.scope_id else None
            ancestors = (ScopeRef(ScopeType.EVENT, parent.event_id),) if parent else ()
            self._decided[scope] = self._decide(scope, ancestors)
        return self._decided

    def require_all(self, scopes: Iterable[RowScope]) -> PolicyDecision:
        wanted = list(scopes)
        decisions = self.decide(wanted)
        for scope in wanted:
            if not decisions[scope].allowed:
                raise PermissionDeniedError(decisions[scope].refusal, details={"policy_id": decisions[scope].policy_id})
        return decisions[wanted[0]]

    def reach(self) -> Reach:
        """The scopes named by grants that allow the action, for the dataset's own query."""
        named: set[RowScope] = set()
        events: set[uuid.UUID] = set()
        for grant in self._actor.grants:
            if grant.role not in RULES[self._actions[0]].roles or not grant.is_live(self._now):
                continue
            if grant.scope.kind == ScopeType.ORGANIZATION:
                return Reach(everything=True)
            if grant.scope.scope_id is not None:
                named.add(RowScope(grant.scope.kind, grant.scope.scope_id))
                if grant.include_descendants:
                    events.add(grant.scope.scope_id)
        return Reach(everything=False, scopes=frozenset(named), events_with_retreats=frozenset(events))
