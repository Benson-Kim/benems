"""How every survey service works: who is acting, what they may reach, and which locks to take.

Staff work as themselves, so row-level security applies to everything they find and change. What a graduate sends is
stored with system rights, once it is shown to be their own, because nobody may write an answer directly.

Locks are taken in the order of ``apps.platform.services.lock_order``: the person answering, accounts, the instrument
or campaign, then the steps below. The outbox and the audit event come last.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
from typing import Any

from django.db import connection
from django.db.models import Model, Q, QuerySet

from apps.identity.domain.policy import RULES, Action, AuthorizationContext, PolicyDecision
from apps.identity.domain.roles import RETREAT_SCOPES, ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.identity.services.authorization import acting_role, authorize, load_actor, require_current
from apps.identity.services.compartments import bound_compartment
from apps.identity.services.locking import hold_accounts
from apps.identity.services.scopes import resolve_scope
from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.rls import ActorContext, rls_transaction
from apps.surveys.models import ScopedRow, SurveyCampaign


class Step(IntEnum):
    """The order of locks on the records themselves. A merge of two graduates locks their allocations first, so
    everything after the beneficiary comes later than any step of finance."""

    BENEFICIARY = 1
    ASSIGNMENT = 21
    DRAFT = 22
    DOCUMENT = 23


@dataclass(frozen=True, slots=True)
class Scope:
    type: ScopeType = ScopeType.ORGANIZATION
    id: uuid.UUID | None = None

    def __post_init__(self) -> None:
        if (self.type is ScopeType.ORGANIZATION) != (self.id is None):
            raise ValidationError("Every scope except the organization needs its id.")

    @classmethod
    def of(cls, row: ScopedRow) -> Scope:
        return cls(ScopeType(row.scope_type), row.scope_id)


@dataclass(frozen=True, slots=True)
class Caller:
    user: AppUser
    now: datetime
    context: ActorContext

    @contextmanager
    def elevated(self) -> Iterator[None]:
        with rls_transaction(self.context.as_system()):
            yield

    def authorize(self, action: Action, scope: Scope) -> PolicyDecision:
        resolved = resolve_scope(scope.type, scope.id, "")
        return authorize(
            self.user,
            action,
            AuthorizationContext(now=self.now, required_scope=resolved.target, scope_ancestors=resolved.ancestors),
        )

    def within_reach(self, action: Action, *, shared: bool = False) -> Q:
        """Rows in the scopes the person's grant covers, by the rule ``authorize`` follows. ``shared`` adds those of
        the whole organization."""
        live = [g for g in load_actor(self.user).grants if g.role in RULES[action].roles and g.is_live(self.now)]
        if any(grant.scope.kind == ScopeType.ORGANIZATION for grant in live):
            return Q()
        named = [grant for grant in live if grant.scope.scope_id is not None]
        found = Q(pk__in=[])
        for grant in named:
            found |= Q(scope_type=grant.scope.kind, scope_id=grant.scope.scope_id)
        events = {grant.scope.scope_id for grant in named if grant.include_descendants}
        if events:
            with self.elevated():
                retreats = list(ScopeNode.objects.filter(parent__in=events).values_list("pk", flat=True))
            found |= Q(scope_type__in=[kind.value for kind in RETREAT_SCOPES], scope_id__in=retreats)
        return found | Q(scope_type=ScopeType.ORGANIZATION.value) if shared and live else found

    def hold_own_account(self) -> None:
        """Keep the person's access as it is until this work commits, and refuse one whose access has changed."""
        with self.elevated():
            hold_accounts(self.user.pk)
            require_current(self.user, AppUser.objects.filter(pk=self.user.pk).first())

    def finish(
        self,
        decision: PolicyDecision,
        action: str,
        resource_type: str,
        resource_id: uuid.UUID,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        record_audit_event(
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id),
            outcome="success",
            actor_id=self.user.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata=metadata or {},
        )


@contextmanager
def reading(user: AppUser, now: datetime) -> Iterator[Caller]:
    with bound_compartment(user) as context, rls_transaction(context):
        yield Caller(user, now, context)


@contextmanager
def writing(user: AppUser, now: datetime) -> Iterator[Caller]:
    with reading(user, now) as caller:
        caller.hold_own_account()
        yield caller


def find[M: Model](rows: QuerySet[M], record_id: uuid.UUID, what: str) -> M:
    """The row, if the caller may see it."""
    row = rows.filter(pk=record_id).first()
    if row is None:
        raise NotFoundError(f"{what} not found.")
    return row


def lock_container[M: Model](rows: QuerySet[M], record_id: uuid.UUID, what: str) -> M:
    """An instrument, campaign or bank item, locked. Call after authorizing: whoever may only read a row cannot lock
    it, and would be told it is missing."""
    assert_lock_rank(LockRank.GOVERNANCE_CONTAINER, what.lower(), names=[record_id])
    return find(rows.select_for_update(of=("self",)), record_id, what)


def hold_campaign(campaign_id: uuid.UUID) -> SurveyCampaign:
    """The campaign, kept from closing until this answer is stored, while others answer it too."""
    assert_lock_rank(LockRank.GOVERNANCE_CONTAINER, "campaign", names=[campaign_id])
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM surveys_surveycampaign WHERE id = %s FOR SHARE", [campaign_id])
    return SurveyCampaign.objects.get(pk=campaign_id)


def before_locking(step: Step, ids: Iterable[uuid.UUID] = ()) -> None:
    """Call immediately before locking rows. ``ids`` names those that may be locked again later."""
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, step.name.lower(), step=step, names=[(step.name, one) for one in ids])
