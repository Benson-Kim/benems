"""How every team service works: who is acting, what they may see, which locks to take and how to finish.

Services read in the caller's own transaction context, so the tables' own access rules apply to what they find. Every
write runs in an ``elevated`` block, which keeps naming the caller, because people hold no right of their own to
change these tables.

Every write takes its locks in the order of ``apps.platform.services.lock_order``. ``hold`` takes the first five:

1. the person locks of the members and accounts involved, by kind and id,
2. the legal hold lock,
3. every account involved, the caller's included,
4. the registered events, schools and sessions the change names, by id,
5. the members, by id,
6. duties, tasks, and the collaborators and history of a task, by the service itself.

The read budget, the outbox message and the audit event follow, in that order. What the caller may do is decided
again once the locks are held, because it can have changed while they waited.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator, Mapping
from collections.abc import Set as AbstractSet
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any

from django.db import IntegrityError, connection
from django.db.models import Model, Q, QuerySet

from apps.beneficiaries.services.sealed_text import SUBJECT_KIND as GRADUATE
from apps.identity.domain.policy import (
    RULES,
    Action,
    Actor,
    AuthorizationContext,
    GrantFacts,
    ScopeRef,
    evaluate_policy,
    has_role_for,
)
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.identity.services.authorization import acting_role, authorize, load_actor, require_current
from apps.identity.services.compartments import bound_compartment
from apps.identity.services.locking import lock_accounts
from apps.platform.domain.errors import AuthRequiredError, NotFoundError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.rls import ActorContext, actor_context_for_user, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.retention.services.erasure import require_not_erased
from apps.retention.services.locks import lock_holds
from apps.teams.domain.enums import DutyScopeType
from apps.teams.domain.rules import Authority, ParticipantFacts, organization_date
from apps.teams.models import DutyAssignment, Task, TaskCollaborator, TeamMember

MEMBER = "team_member"
DUTY = "duty_assignment"
TASK = "team_task"
TEAM_ROLES = RULES[Action.TEAM_VIEW].roles
# Everyone who works on events, including those who run nothing: they see the current work of their events.
TASK_STAFF_ROLES = TEAM_ROLES | {Role.US_BOARD_LIAISON, Role.GRADUATE_FACILITATOR, Role.MISSION_TEAM_MEMBER}


@dataclass(frozen=True, slots=True)
class Caller:
    user: AppUser
    now: datetime
    context: ActorContext
    actor: Actor

    @property
    def today(self) -> date:
        return organization_date(self.now)

    def may(self, action: Action, target: Target | None = None) -> bool:
        """Whether the action is open to this person here, for deciding what a page offers."""
        return evaluate_policy(self.actor, action, _policy_context(self.now, target)).allowed

    def may_somewhere(self, action: Action) -> bool:
        return has_role_for(self.actor, action, self.now)

    def may_see_accounts(self) -> bool:
        return self.may(Action.ACCESS_VIEW) or self.may(Action.ACCESS_GRANT)

    def live_grants(self, roles: AbstractSet[Role] | None = None) -> list[GrantFacts]:
        return [
            grant for grant in self.actor.grants if grant.is_live(self.now) and (roles is None or grant.role in roles)
        ]

    def authorize(self, action: Action, target: Target | None = None) -> Authority:
        """Decided on the caller's access as it stands at this moment."""
        decision = authorize(self.user, action, _policy_context(self.now, target))
        return Authority(acting_role(decision), decision.policy_id)

    @contextmanager
    def elevated(self) -> Iterator[None]:
        with rls_transaction(self.context.as_system()):
            yield


@dataclass(frozen=True, slots=True)
class Target:
    """The event, session or school a duty or task belongs to; without one, the whole organization."""

    kind: ScopeType = ScopeType.ORGANIZATION
    scope_id: uuid.UUID | None = None
    event_id: uuid.UUID | None = None

    @property
    def scope_ids(self) -> frozenset[uuid.UUID]:
        return frozenset(one for one in (self.scope_id, self.event_id) if one is not None)


ORGANIZATION = Target()


def _policy_context(now: datetime, target: Target | None) -> AuthorizationContext:
    if target is None or target.scope_id is None:
        return AuthorizationContext(now=now)
    ancestors = (ScopeRef(ScopeType.EVENT, target.event_id),) if target.event_id else ()
    return AuthorizationContext(
        now=now, required_scope=ScopeRef(target.kind, target.scope_id), scope_ancestors=ancestors
    )


def duty_target(scope_type: str, scope_id: uuid.UUID | None) -> Target:
    return Target(ScopeType(scope_type), scope_id)


def task_target(event_id: uuid.UUID | None, session_id: uuid.UUID | None) -> Target:
    """A task of a retreat session belongs to that session, and through it to the event."""
    if session_id is not None:
        return Target(ScopeType.RETREAT_SESSION, session_id, event_id)
    return Target(ScopeType.EVENT, event_id) if event_id is not None else ORGANIZATION


@contextmanager
def reading(user: AppUser, now: datetime) -> Iterator[Caller]:
    with bound_compartment(user) as context, rls_transaction(context):
        yield Caller(user, now, context, load_actor(user))


@contextmanager
def reading_own(user: AppUser, now: datetime) -> Iterator[Caller]:
    """For what is the person's own whatever access they have, so it asks for no grant and counts none."""
    signed_in = actor_context_for_user(user)
    if signed_in is None:
        raise AuthRequiredError
    context = replace(signed_in, active_grant_id=None)
    with rls_transaction(context):
        yield Caller(user, now, context, replace(load_actor(user), grants=()))


@contextmanager
def writing(user: AppUser, now: datetime) -> Iterator[Caller]:
    with bound_compartment(user) as context, rls_transaction(context):
        # A task and its history are written one after the other. Writing an audit event ends the wait for the
        # rest of the transaction, which would refuse a second change made in the same one.
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL DEFERRED")
        yield Caller(user, now, context, load_actor(user))


# --- What the caller may find ---------------------------------------------------------------------
#
# The database decides the same thing again for itself; a test compares the two.


@dataclass(frozen=True, slots=True)
class _Reach:
    """The scopes that live grants in some of the caller's roles open."""

    organization: bool
    events: frozenset[uuid.UUID]
    events_with_sessions: frozenset[uuid.UUID]
    sessions: frozenset[uuid.UUID]
    schools: frozenset[uuid.UUID]


def _reach(caller: Caller, roles: AbstractSet[Role]) -> _Reach:
    grants = caller.live_grants(roles)

    def ids(kind: ScopeType, *, extended: bool = False) -> frozenset[uuid.UUID]:
        return frozenset(
            grant.scope.scope_id
            for grant in grants
            if grant.scope.kind == kind
            and grant.scope.scope_id is not None
            and (grant.include_descendants or not extended)
        )

    return _Reach(
        organization=any(grant.scope.kind == ScopeType.ORGANIZATION for grant in grants),
        events=ids(ScopeType.EVENT),
        events_with_sessions=ids(ScopeType.EVENT, extended=True),
        sessions=ids(ScopeType.RETREAT_SESSION),
        schools=ids(ScopeType.SCHOOL),
    )


def _tasks_in(reach: _Reach) -> Q:
    if reach.organization:
        return Q()
    return (
        Q(session_scope_id__isnull=True, event_scope_id__in=reach.events)
        | Q(session_scope_id__in=reach.sessions)
        | Q(session_scope_id__isnull=False, event_scope_id__in=reach.events_with_sessions)
    )


def own_member(caller: Caller) -> TeamMember | None:
    return TeamMember.objects.filter(user_id=caller.user.pk, archived_at__isnull=True).first()


def as_participant(caller: Caller, own: TeamMember) -> ParticipantFacts:
    return ParticipantFacts(own.facts, frozenset(grant.role.value for grant in caller.live_grants()))


def visible_members(caller: Caller) -> QuerySet[TeamMember]:
    """The whole list for team staff across the organization, and current members for other staff."""
    if _reach(caller, TEAM_ROLES).organization:
        return TeamMember.objects.all()
    current = TeamMember.objects.filter(archived_at__isnull=True)
    return current if caller.live_grants(TASK_STAFF_ROLES) else current.filter(user_id=caller.user.pk)


def visible_duties(caller: Caller) -> QuerySet[DutyAssignment]:
    reach = _reach(caller, TEAM_ROLES)
    if reach.organization:
        return DutyAssignment.objects.all()
    own = own_member(caller)
    return DutyAssignment.objects.filter(
        Q(scope_type=DutyScopeType.EVENT.value, scope_id__in=reach.events)
        | Q(scope_type=DutyScopeType.SCHOOL.value, scope_id__in=reach.schools)
        | (Q(member_id=own.pk) if own else Q(pk__in=[]))
    )


def visible_tasks(caller: Caller) -> QuerySet[Task]:
    """Team staff see their scope's tasks, archived ones included; other staff see the current ones; everyone
    sees the current tasks they take part in."""
    current = _tasks_in(_reach(caller, TASK_STAFF_ROLES))
    own = own_member(caller)
    if own is not None:
        joined = TaskCollaborator.objects.filter(member_id=own.pk).values("task_id")
        # An empty condition means every task, which adding one more would narrow.
        current = current and current | Q(owner_id=own.pk) | Q(pk__in=joined)
    managed = _tasks_in(_reach(caller, TEAM_ROLES))
    return Task.objects.filter(managed | (Q(archived_at__isnull=True) & current)) if managed else Task.objects.all()


# --- Locks ----------------------------------------------------------------------------------------


def _share_scopes(ids: Iterable[uuid.UUID]) -> None:
    """Keep these rows as they are until the transaction ends, without making others who only read them wait."""
    assert_lock_rank(LockRank.SCOPE_NODE, "scopes")
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM identity_scopenode WHERE id = ANY(%s) ORDER BY id FOR SHARE", [sorted(ids)])


def _share_members(ids: Iterable[uuid.UUID]) -> None:
    """The same for members."""
    assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "team members")
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM teams_teammember WHERE id = ANY(%s) ORDER BY id FOR SHARE", [sorted(ids)])


@dataclass(frozen=True, slots=True)
class Held:
    """What ``hold`` locked, as it stands now. An id that names nothing is missing."""

    accounts: Mapping[uuid.UUID, AppUser] = field(default_factory=dict)
    scopes: Mapping[uuid.UUID, ScopeNode] = field(default_factory=dict)
    members: Mapping[uuid.UUID, TeamMember] = field(default_factory=dict)

    def member(self, member_id: uuid.UUID) -> TeamMember:
        found = self.members.get(member_id)
        if found is None:
            raise NotFoundError("Team member not found.")
        return found


def linking(graduate_id: uuid.UUID | None) -> dict[str, list[uuid.UUID]]:
    """The graduate a member or task is about to name, for ``joining``."""
    return {GRADUATE: [graduate_id]} if graduate_id else {}


def hold(
    caller: Caller,
    *,
    joining: Mapping[str, Iterable[uuid.UUID]] | None = None,
    with_legal_holds: bool = False,
    accounts: Iterable[uuid.UUID | None] = (),
    scopes: Iterable[uuid.UUID] = (),
    members: Iterable[uuid.UUID] = (),
    changing_members: bool = False,
) -> Held:
    """Take every lock a change needs, in the order above, and refuse a caller whose access has changed since.
    Changing someone's grants changes their account, so the grants already read stay true while it is held.

    ``joining`` names, by kind, the people who are about to gain a record; one whose erasure has begun gains
    none."""
    wanted_scopes, wanted_members = frozenset(scopes), frozenset(members)
    for kind, people in sorted((joining or {}).items()):
        require_not_erased(kind, people)
    if with_legal_holds:
        lock_holds()
    with caller.elevated():
        held_accounts = lock_accounts(caller.user.pk, *accounts)
        require_current(caller.user, held_accounts.get(caller.user.pk))
        if wanted_scopes:
            _share_scopes(wanted_scopes)
        if changing_members:
            assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "team members")
            rows = TeamMember.objects.select_for_update().filter(pk__in=wanted_members).order_by("pk")
            held_members = {row.pk: row for row in rows}
        else:
            if wanted_members:
                _share_members(wanted_members)
            held_members = TeamMember.objects.in_bulk(wanted_members)
        return Held(held_accounts, ScopeNode.objects.in_bulk(wanted_scopes), held_members)


# --- Finishing ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Notice:
    """Something a person should hear about. It carries ids only; the text is written when it is sent."""

    event_type: str
    payload: Mapping[str, str]


def mark_read(caller: Caller, resource_type: str, record_ids: Iterable[uuid.UUID]) -> None:
    guard_sensitive_read(actor_id=caller.user.pk, resource_type=resource_type, record_ids=record_ids, now=caller.now)


def finish(
    caller: Caller,
    authority: Authority,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    metadata: Mapping[str, Any],
    *,
    reads: Iterable[uuid.UUID] | None = None,
    notices: Iterable[Notice] = (),
) -> None:
    """``reads`` are the ids the response shows, when they are not the changed record's own."""
    if reads is None:
        mark_read(caller, resource_type, [resource_id])
    else:
        mark_read(caller, MEMBER, reads)
    for notice in notices:
        enqueue_outbox_event(notice.event_type, notice.payload)
    record_audit_event(
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        outcome="success",
        actor_id=caller.user.pk,
        actor_role=authority.role,
        policy_id=authority.policy_id,
        metadata=metadata,
    )


def broke(error: IntegrityError, constraint: str) -> bool:
    """Whether ``constraint`` is the one that refused the row, so no other failure is reported as this one."""
    diagnostics = getattr(error.__cause__, "diag", None)
    return diagnostics is not None and diagnostics.constraint_name == constraint


def names_of(model_ids: Iterable[uuid.UUID | None], model: type[Model], column: str = "name") -> dict[uuid.UUID, str]:
    """Needs system rights: a record the caller may see can name a person or place that they may not list."""
    wanted = {one for one in model_ids if one is not None}
    return dict(model._default_manager.filter(pk__in=wanted).values_list("pk", column)) if wanted else {}
