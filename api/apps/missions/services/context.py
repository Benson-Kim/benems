"""How every programme service works: who is acting, which locks to take and how to finish.

Services read in the caller's own context, so the tables' access rules apply to what they find. Every write runs in
an ``elevated`` block, which keeps naming the caller, because people hold no right of their own to change these
tables.

Every write takes its locks in the order of ``apps.platform.services.lock_order``:

1. the person locks of the team members involved, by id,
2. the name of an event that is registered or renamed,
3. every account involved, the caller's included,
4. the registered scopes,
5. the event at the root of the programme, which every change to any part of it takes, then its visits and retreat,
   then the retreat's days, then their sessions, by id,
6. the team members, by id, and then the schedule lock of each, by id,
7. everything else, by id.

The read budget, the outbox message and the audit event follow, in that order.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from enum import IntEnum
from typing import Any

from django.db import connection
from django.db.models import Model

from apps.identity.domain.policy import (
    RULES,
    Action,
    Actor,
    AuthorizationContext,
    PolicyDecision,
    ScopeRef,
    evaluate_policy,
    has_role_for,
)
from apps.identity.domain.roles import ScopeType, SensitivityTier
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, authorize, load_actor, require_current
from apps.identity.services.compartments import bound_compartment
from apps.identity.services.locking import lock_accounts
from apps.missions.domain.rules import ORGANIZATION_TIME_ZONE
from apps.missions.models import ProgrammeEvent, RetreatDay, RetreatSession
from apps.platform.domain.errors import PermissionDeniedError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.rls import ActorContext, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.retention.services.erasure import require_not_erased
from apps.retention.services.locks import lock_subject
from apps.teams.domain.errors import MemberUnavailableError
from apps.teams.models import TeamMember

EVENT = "programme_event"
RETREAT_DAY = "retreat_day"
RETREAT_SESSION = "retreat_session"
PARTICIPATION = "event_participation"
ASSIGNMENT = "volunteer_assignment"
LOGISTICS = "logistics_item"
SCHOOL_COUNT = "school_cohort_count"
APPROVAL = "plan_approval"
PACK = "operations_pack"
MEMBER = "team_member"


@dataclass(frozen=True, slots=True)
class Target:
    """What an action is done to, and the events that contain it, nearest first."""

    kind: ScopeType = ScopeType.ORGANIZATION
    scope_id: uuid.UUID | None = None
    within: tuple[uuid.UUID, ...] = ()


ORGANIZATION = Target()


def event_target(event: ProgrammeEvent) -> Target:
    return Target(ScopeType.EVENT, event.pk, (event.parent_event_id,) if event.parent_event_id else ())


def day_target(day: RetreatDay, retreat: ProgrammeEvent) -> Target:
    return Target(ScopeType.RETREAT_DAY, day.pk, (retreat.pk, *event_target(retreat).within))


def session_targets(session: RetreatSession, day: RetreatDay, retreat: ProgrammeEvent) -> tuple[Target, Target]:
    """Whoever runs a day also runs its sessions."""
    day_itself = day_target(day, retreat)
    return Target(ScopeType.RETREAT_SESSION, session.pk, day_itself.within), day_itself


def _policy_context(
    now: datetime, target: Target, sensitivity: SensitivityTier, with_children: bool
) -> AuthorizationContext:
    return AuthorizationContext(
        now=now,
        required_scope=ScopeRef(target.kind, target.scope_id) if target.scope_id else None,
        scope_ancestors=tuple(ScopeRef(ScopeType.EVENT, one) for one in target.within),
        sensitivity=sensitivity,
        delegates_descendants=with_children,
    )


@dataclass(frozen=True, slots=True)
class Caller:
    user: AppUser
    now: datetime
    context: ActorContext
    actor: Actor

    @property
    def today(self) -> date:
        return self.now.astimezone(ORGANIZATION_TIME_ZONE).date()

    def may(
        self,
        action: Action,
        *targets: Target,
        sensitivity: SensitivityTier = SensitivityTier.STANDARD,
        with_children: bool = False,
    ) -> bool:
        """Whether the action is open to this person on any of ``targets``, for deciding what a page offers."""
        return any(
            evaluate_policy(self.actor, action, _policy_context(self.now, one, sensitivity, with_children)).allowed
            for one in targets or (ORGANIZATION,)
        )

    def authorize(
        self,
        action: Action,
        *targets: Target,
        sensitivity: SensitivityTier = SensitivityTier.STANDARD,
        with_children: bool = False,
    ) -> PolicyDecision:
        """Decided once, on the first of ``targets`` that allows it, before any lock is taken. ``hold_caller`` or the
        registration of a scope then proves that the caller's access has not changed since.

        ``with_children``: the action reaches the child activities, so the caller must cover those too."""
        refusal: PermissionDeniedError | None = None
        for one in targets or (ORGANIZATION,):
            try:
                return authorize(self.user, action, _policy_context(self.now, one, sensitivity, with_children))
            except PermissionDeniedError as error:
                refusal = refusal or error
        raise refusal or PermissionDeniedError()

    def authorize_each(
        self, actions: Iterable[Action], *targets: Target, with_children: bool = False
    ) -> PolicyDecision:
        """All of ``actions`` must be allowed. Returns the first decision, for the audit trail."""
        decisions = []
        for action in sorted(set(actions)):
            decisions.append(self.authorize(action, *targets, with_children=with_children))
        return decisions[0]

    def authorize_somewhere(self, action: Action) -> None:
        """For what is open to anyone who may do ``action`` to at least one record."""
        if not has_role_for(self.actor, action, self.now):
            raise PermissionDeniedError(RULES[action].refusal)

    @contextmanager
    def elevated(self) -> Iterator[None]:
        with rls_transaction(self.context.as_system()):
            yield


@contextmanager
def acting(user: AppUser, now: datetime) -> Iterator[Caller]:
    """One transaction in the caller's own context, for a read or a write."""
    with bound_compartment(user) as context, rls_transaction(context):
        yield Caller(user, now, context, load_actor(user))


# --- Locks ----------------------------------------------------------------------------------------


class ProgrammeStep(IntEnum):
    """The parts of a programme, in the order they are locked."""

    ROOT = 0
    EVENT = 1
    DAY = 2
    SESSION = 3


def before_locking(step: ProgrammeStep, *part_ids: uuid.UUID) -> None:
    """Call right before locking parts of a programme."""
    assert_lock_rank(LockRank.GOVERNANCE_CONTAINER, f"programme {step.name.lower()}", step=step, names=part_ids)


def before_locking_records(label: str) -> None:
    """Call right before locking what belongs to a programme, such as its bookings."""
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, label)


def named(*member_ids: uuid.UUID | None) -> frozenset[uuid.UUID]:
    return frozenset(one for one in member_ids if one is not None)


def hold_people(member_ids: Iterable[uuid.UUID]) -> None:
    """Take turns with the erasure of these people, and refuse to name one whose erasure has begun."""
    if wanted := frozenset(member_ids):
        require_not_erased(MEMBER, wanted)


def await_erasure(member_ids: Iterable[uuid.UUID]) -> None:
    """Take turns with the erasure of these people, for a copy of what is stored about them. Someone already erased is
    no obstacle: the copy then has no name to hold."""
    for one in sorted(frozenset(member_ids)):
        lock_subject(MEMBER, one)


def hold_caller(caller: Caller, joining: Iterable[uuid.UUID] = ()) -> None:
    """The locks every change starts with. Changing someone's grants changes their account, so what was authorized
    on the grants already read still holds while it is locked. ``joining`` are the members about to be named."""
    hold_people(joining)
    with caller.elevated():
        held = lock_accounts(caller.user.pk)
        require_current(caller.user, held.get(caller.user.pk))


def hold_members(caller: Caller, member_ids: Iterable[uuid.UUID]) -> Mapping[uuid.UUID, TeamMember]:
    """Keep these members as they are until the transaction ends, and refuse one who takes no work any more."""
    wanted = sorted(frozenset(member_ids))
    if not wanted:
        return {}
    assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "team members", names=wanted)
    with caller.elevated():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 FROM teams_teammember WHERE id = ANY(%s) ORDER BY id FOR SHARE", [wanted])
        found = TeamMember.objects.in_bulk(wanted)
    if len(found) != len(wanted) or not all(member.facts.takes_work(caller.today) for member in found.values()):
        raise MemberUnavailableError()
    return found


def hold_schedules(member_ids: Iterable[uuid.UUID]) -> None:
    """Changes to one person's bookings take turns. The database takes the same lock for a confirmed one."""
    wanted = sorted(frozenset(member_ids))
    if not wanted:
        return
    assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "schedules", step=1, names=[("schedule", one) for one in wanted])
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            for member_id in wanted:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"missions.schedule:{member_id}"]
                )


# --- Finishing ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Notice:
    """Something a person should hear about. It carries ids only; the text is written when it is sent."""

    event_type: str
    payload: Mapping[str, str]


def mark_read(caller: Caller, resource_type: str, record_ids: Iterable[uuid.UUID]) -> None:
    ids = tuple(record_ids)
    if ids:
        guard_sensitive_read(actor_id=caller.user.pk, resource_type=resource_type, record_ids=ids, now=caller.now)


def finish(
    caller: Caller,
    decision: PolicyDecision,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    metadata: Mapping[str, Any],
    *,
    notices: Iterable[Notice] = (),
) -> None:
    mark_read(caller, resource_type, [resource_id])
    for notice in notices:
        enqueue_outbox_event(notice.event_type, notice.payload)
    record_audit_event(
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        outcome="success",
        actor_id=caller.user.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata=metadata,
    )


def names_of(ids: Iterable[uuid.UUID | None], model: type[Model], column: str = "name") -> dict[uuid.UUID, str]:
    """Needs system rights: a record the caller may see can name a person or place that they may not list."""
    wanted = {one for one in ids if one is not None}
    return dict(model._default_manager.filter(pk__in=wanted).values_list("pk", column)) if wanted else {}
