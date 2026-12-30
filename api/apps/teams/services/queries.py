"""What each team page reads.

Every query starts from what the caller may see, so the counts cover the same records as the lists. Names are
looked up with system rights afterwards, because a record someone may see can name a person or an event that they
may not list.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime

from django.db.models import Count, Q

from apps.identity.domain.policy import RULES, Action, AuthorizationContext
from apps.identity.models import AppUser, ScopeNode
from apps.identity.services.authorization import authorize
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError
from apps.platform.domain.text import fold_label
from apps.platform.services.paging import Keyset, cursor_page
from apps.teams.domain import rules
from apps.teams.domain.enums import (
    DutyPeriod,
    DutyScopeType,
    DutyType,
    TaskChangeKind,
    TaskCommand,
    TaskState,
    TeamMemberStatus,
    TeamVolunteerRole,
)
from apps.teams.domain.errors import TaskMoveDeniedError
from apps.teams.models import (
    DutyAssignment,
    Task,
    TaskChange,
    TaskCollaborator,
    TeamMember,
    TeamMemberVolunteerRole,
)
from apps.teams.services.context import (
    MEMBER,
    TASK,
    Caller,
    as_participant,
    duty_target,
    mark_read,
    names_of,
    own_member,
    reading,
    reading_own,
    task_target,
    visible_duties,
    visible_members,
    visible_tasks,
)

UNKNOWN = "Unknown"


@dataclass(frozen=True, slots=True)
class Listing[T]:
    items: list[T]
    next_cursor: str | None


def _keyset(resource: str, caller: Caller, filters: object, ordering: tuple[str, ...]) -> Keyset:
    """A cursor works only for the person, list, filters and order it was made for."""
    canonical = json.dumps(asdict(filters), default=str, sort_keys=True)  # type: ignore[call-overload]
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]
    return Keyset(f"teams.{resource}.{caller.user.pk}.{digest}", ordering)


def _is_open() -> Q:
    return Q(archived_at__isnull=True) & ~Q(state__in=[state.value for state in rules.CLOSED_STATES])


# --- Members --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MemberView:
    member: TeamMember
    status: TeamMemberStatus
    volunteer_roles: list[TeamVolunteerRole]
    has_login: bool
    # Set only for people who administer accounts.
    user_id: uuid.UUID | None
    current_duties: int
    open_tasks: int


@dataclass(frozen=True, slots=True)
class MemberFilters:
    search: str | None = None
    status: TeamMemberStatus | None = None
    volunteer_role: TeamVolunteerRole | None = None
    volunteers_only: bool = False
    archived: bool = False
    sort: str = "name"


MEMBER_SORTS: Mapping[str, tuple[str, ...]] = {
    "name": ("name_key", "id"),
    "-name": ("-name_key", "-id"),
    "-created_at": ("-created_at", "-id"),
}


def _member_status(status: TeamMemberStatus, today: date) -> Q:
    """The database form of ``MemberFacts.status``, for a member who is not archived."""
    ended = Q(active_until__isnull=False, active_until__lt=today)
    if status == TeamMemberStatus.INACTIVE:
        return ended
    return ~ended & Q(on_leave=status == TeamMemberStatus.ON_LEAVE)


def _duty_period(period: DutyPeriod, today: date) -> Q:
    """The database form of ``rules.duty_period``."""
    past = Q(until_date__isnull=False, until_date__lt=today)
    upcoming = Q(from_date__isnull=False, from_date__gt=today)
    if period == DutyPeriod.PAST:
        return past
    return ~past & (upcoming if period == DutyPeriod.UPCOMING else ~upcoming)


def _member_views(caller: Caller, members: Sequence[TeamMember]) -> list[MemberView]:
    ids = [member.pk for member in members]
    roles: dict[uuid.UUID, list[TeamVolunteerRole]] = defaultdict(list)
    # Roles are part of the member, whom the caller may see.
    with caller.elevated():
        for member_id, role in (
            TeamMemberVolunteerRole.objects.filter(member__in=ids).order_by("role").values_list("member_id", "role")
        ):
            roles[member_id].append(TeamVolunteerRole(role))
    duties = dict(
        visible_duties(caller)
        .filter(_duty_period(DutyPeriod.CURRENT, caller.today), member__in=ids)
        .values_list("member_id")
        .annotate(total=Count("pk"))
    )
    tasks = dict(
        visible_tasks(caller).filter(_is_open(), owner__in=ids).values_list("owner_id").annotate(total=Count("pk"))
    )
    shows_accounts = caller.may_see_accounts()
    return [
        MemberView(
            member=member,
            status=member.facts.status(caller.today),
            volunteer_roles=roles[member.pk],
            has_login=member.user_id is not None,
            user_id=member.user_id if shows_accounts else None,
            current_duties=duties.get(member.pk, 0),
            open_tasks=tasks.get(member.pk, 0),
        )
        for member in members
    ]


def member_view(caller: Caller, member: TeamMember) -> MemberView:
    return _member_views(caller, [member])[0]


def _require_team_staff(caller: Caller) -> None:
    """Team staff of a single event may open these pages too; what they see there stays limited."""
    if not caller.may_somewhere(Action.TEAM_VIEW):
        rule = RULES[Action.TEAM_VIEW]
        raise PermissionDeniedError(rule.refusal, details={"policy_id": f"{rule.policy_id}:role-denied"})


def list_members(
    user: AppUser, filters: MemberFilters, *, cursor: str | None, limit: int, now: datetime
) -> Listing[MemberView]:
    with reading(user, now) as caller:
        _require_team_staff(caller)
        members = visible_members(caller).filter(archived_at__isnull=not filters.archived)
        if filters.search:
            members = members.filter(
                Q(name_key__contains=fold_label(filters.search)) | Q(county__icontains=filters.search)
            )
        if filters.status is not None:
            members = members.filter(_member_status(filters.status, caller.today))
        if filters.volunteer_role is not None or filters.volunteers_only:
            held = TeamMemberVolunteerRole.objects.all()
            if filters.volunteer_role is not None:
                held = held.filter(role=filters.volunteer_role.value)
            members = members.filter(pk__in=held.values("member_id"))
        page = cursor_page(
            members, _keyset("members", caller, filters, MEMBER_SORTS[filters.sort]), cursor=cursor, limit=limit
        )
        views = _member_views(caller, page.items)
        mark_read(caller, MEMBER, [member.pk for member in page.items])
        return Listing(views, page.next_cursor)


def get_member(user: AppUser, member_id: uuid.UUID, *, now: datetime) -> MemberView:
    with reading(user, now) as caller:
        _require_team_staff(caller)
        member = visible_members(caller).filter(pk=member_id).first()
        if member is None:
            raise NotFoundError("Team member not found.")
        view = member_view(caller, member)
        mark_read(caller, MEMBER, [member.pk])
        return view


def get_my_member(user: AppUser, *, now: datetime) -> MemberView | None:
    """The caller's own record, or None for an account that no current team member uses."""
    with reading_own(user, now) as caller:
        own = own_member(caller)
        return member_view(caller, own) if own else None


# --- Duties ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DutyView:
    duty: DutyAssignment
    member_name: str
    handover_to_member_name: str | None
    scope_name: str | None
    period: DutyPeriod
    can_manage: bool

    @property
    def people(self) -> frozenset[uuid.UUID]:
        return frozenset(one for one in (self.duty.member_id, self.duty.handover_to_member_id) if one is not None)


@dataclass(frozen=True, slots=True)
class DutyFilters:
    member_id: uuid.UUID | None = None
    duty: DutyType | None = None
    scope_type: DutyScopeType | None = None
    scope_id: uuid.UUID | None = None
    period: DutyPeriod | None = None


def _duty_views(caller: Caller, duties: Sequence[DutyAssignment]) -> list[DutyView]:
    with caller.elevated():
        people = names_of((one for duty in duties for one in (duty.member_id, duty.handover_to_member_id)), TeamMember)
        scopes = names_of((duty.scope_id for duty in duties), ScopeNode)
    return [
        DutyView(
            duty=duty,
            member_name=people.get(duty.member_id, UNKNOWN),
            handover_to_member_name=(
                people.get(duty.handover_to_member_id, UNKNOWN) if duty.handover_to_member_id else None
            ),
            scope_name=scopes.get(duty.scope_id, UNKNOWN) if duty.scope_id else None,
            period=rules.duty_period(duty.from_date, duty.until_date, caller.today),
            can_manage=caller.may(Action.TEAM_MANAGE, duty_target(duty.scope_type, duty.scope_id)),
        )
        for duty in duties
    ]


def duty_view(caller: Caller, duty: DutyAssignment) -> DutyView:
    return _duty_views(caller, [duty])[0]


def list_duties(
    user: AppUser, filters: DutyFilters, *, cursor: str | None, limit: int, now: datetime
) -> Listing[DutyView]:
    with reading(user, now) as caller:
        duties = visible_duties(caller)
        if filters.member_id is not None:
            duties = duties.filter(member_id=filters.member_id)
        if filters.duty is not None:
            duties = duties.filter(duty=filters.duty.value)
        if filters.scope_type is not None:
            duties = duties.filter(scope_type=filters.scope_type.value)
        if filters.scope_id is not None:
            duties = duties.filter(scope_id=filters.scope_id)
        if filters.period is not None:
            duties = duties.filter(_duty_period(filters.period, caller.today))
        page = cursor_page(
            duties, _keyset("duties", caller, filters, ("-created_at", "-id")), cursor=cursor, limit=limit
        )
        views = _duty_views(caller, page.items)
        mark_read(caller, MEMBER, {one for view in views for one in view.people})
        return Listing(views, page.next_cursor)


def get_duty(user: AppUser, duty_id: uuid.UUID, *, now: datetime) -> DutyView:
    with reading(user, now) as caller:
        duty = visible_duties(caller).filter(pk=duty_id).first()
        if duty is None:
            raise NotFoundError("Duty not found.")
        view = duty_view(caller, duty)
        mark_read(caller, MEMBER, view.people)
        return view


def get_handover(
    user: AppUser, duty_id: uuid.UUID, next_duty_id: uuid.UUID, *, now: datetime
) -> tuple[DutyView, DutyView]:
    """A duty that was handed over, and the one that followed it."""
    with reading(user, now) as caller:
        found = {duty.pk: duty for duty in visible_duties(caller).filter(pk__in=[duty_id, next_duty_id])}
        if len(found) != 2:
            raise NotFoundError("Duty not found.")
        handed_over, next_duty = _duty_views(caller, [found[duty_id], found[next_duty_id]])
        mark_read(caller, MEMBER, handed_over.people | next_duty.people)
        return handed_over, next_duty


# --- Tasks ----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PersonName:
    member_id: uuid.UUID
    name: str


@dataclass(frozen=True, slots=True)
class TaskView:
    task: Task
    owner_name: str
    collaborators: list[PersonName]
    event_name: str | None
    session_name: str | None
    is_overdue: bool
    can_manage: bool
    # The steps open to the caller now, by the same rules as taking them.
    allowed_commands: list[TaskCommand]


@dataclass(frozen=True, slots=True)
class TaskFilters:
    search: str | None = None
    state: TaskState | None = None
    open_only: bool = False
    overdue: bool = False
    owner_id: uuid.UUID | None = None
    mine: bool = False
    event_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    graduate_id: uuid.UUID | None = None
    required_for_event: bool | None = None
    archived: bool = False
    sort: str = "-created_at"


TASK_SORTS: Mapping[str, tuple[str, ...]] = {
    "-created_at": ("-created_at", "-id"),
    "created_at": ("created_at", "id"),
    "title": ("title", "id"),
    "-updated_at": ("-updated_at", "-id"),
}


def _allowed_commands(
    caller: Caller, task: Task, *, can_manage: bool, participant: rules.ParticipantFacts | None
) -> list[TaskCommand]:
    if task.archived_at is not None:
        return []
    manager = rules.Authority("", "") if can_manage else None
    allowed = []
    for command, move in rules.MOVES.items():
        if TaskState(task.state) not in move.sources:
            continue
        try:
            rules.decide_task_transition_authority(
                command, manager=manager, participant=participant, today=caller.today
            )
        except TaskMoveDeniedError:
            continue
        allowed.append(command)
    return allowed


def _task_views(caller: Caller, tasks: Sequence[Task]) -> list[TaskView]:
    own = own_member(caller)
    joined: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    with caller.elevated():
        for task_id, member_id in TaskCollaborator.objects.filter(task__in=[task.pk for task in tasks]).values_list(
            "task_id", "member_id"
        ):
            joined[task_id].append(member_id)
        people = names_of(
            [*(task.owner_id for task in tasks), *(one for ids in joined.values() for one in ids)], TeamMember
        )
        scopes = names_of((one for task in tasks for one in (task.event_scope_id, task.session_scope_id)), ScopeNode)
    views = []
    for task in tasks:
        can_manage = caller.may(Action.TEAM_MANAGE, task_target(task.event_scope_id, task.session_scope_id))
        takes_part = own is not None and (own.pk == task.owner_id or own.pk in joined[task.pk])
        views.append(
            TaskView(
                task=task,
                owner_name=people.get(task.owner_id, UNKNOWN),
                collaborators=sorted(
                    (PersonName(one, people.get(one, UNKNOWN)) for one in joined[task.pk]),
                    key=lambda person: (person.name, person.member_id),
                ),
                event_name=scopes.get(task.event_scope_id, UNKNOWN) if task.event_scope_id else None,
                session_name=scopes.get(task.session_scope_id, UNKNOWN) if task.session_scope_id else None,
                is_overdue=rules.is_overdue(TaskState(task.state), task.due_date, caller.today),
                can_manage=can_manage,
                allowed_commands=_allowed_commands(
                    caller,
                    task,
                    can_manage=can_manage,
                    participant=as_participant(caller, own) if own is not None and takes_part else None,
                ),
            )
        )
    return views


def task_view(caller: Caller, task: Task) -> TaskView:
    return _task_views(caller, [task])[0]


def _taking_part(member: TeamMember | None) -> Q:
    if member is None:
        return Q(pk__in=[])
    return Q(owner=member) | Q(pk__in=TaskCollaborator.objects.filter(member=member).values("task_id"))


def list_tasks(
    user: AppUser, filters: TaskFilters, *, cursor: str | None, limit: int, now: datetime
) -> Listing[TaskView]:
    with reading(user, now) as caller:
        tasks = visible_tasks(caller).filter(archived_at__isnull=not filters.archived)
        if filters.search:
            tasks = tasks.filter(Q(title__icontains=filters.search) | Q(description__icontains=filters.search))
        if filters.state is not None:
            tasks = tasks.filter(state=filters.state.value)
        if filters.open_only:
            tasks = tasks.exclude(state__in=[state.value for state in rules.CLOSED_STATES])
        if filters.overdue:
            tasks = tasks.filter(_is_open(), due_date__lt=caller.today)
        if filters.mine:
            tasks = tasks.filter(_taking_part(own_member(caller)))
        if filters.required_for_event is not None:
            tasks = tasks.filter(required_for_event=filters.required_for_event)
        for column, value in (
            ("owner_id", filters.owner_id),
            ("event_scope_id", filters.event_id),
            ("session_scope_id", filters.session_id),
            ("graduate_id", filters.graduate_id),
        ):
            if value is not None:
                tasks = tasks.filter(**{column: value})
        page = cursor_page(
            tasks, _keyset("tasks", caller, filters, TASK_SORTS[filters.sort]), cursor=cursor, limit=limit
        )
        views = _task_views(caller, page.items)
        mark_read(caller, TASK, [task.pk for task in page.items])
        return Listing(views, page.next_cursor)


def get_task(user: AppUser, task_id: uuid.UUID, *, now: datetime) -> TaskView:
    with reading(user, now) as caller:
        task = visible_tasks(caller).filter(pk=task_id).first()
        if task is None:
            raise NotFoundError("Task not found.")
        view = task_view(caller, task)
        mark_read(caller, TASK, [task.pk])
        return view


@dataclass(frozen=True, slots=True)
class HistoryStep:
    id: uuid.UUID
    kind: TaskChangeKind
    from_state: TaskState | None
    to_state: TaskState | None
    from_owner_name: str | None
    to_owner_name: str | None
    reason: str
    actor_name: str
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class _HistoryOf:
    task_id: uuid.UUID


def _member_id(value: str) -> uuid.UUID | None:
    return uuid.UUID(value) if value else None


def _actor_name(actor: AppUser | None, *, shows_accounts: bool) -> str:
    """An account without a name is told apart by its email address, which only those who administer accounts see."""
    if actor is None:
        return UNKNOWN
    return actor.display_name or (actor.email if shows_accounts else UNKNOWN)


def _history_steps(caller: Caller, changes: Sequence[TaskChange]) -> list[HistoryStep]:
    moves = [change for change in changes if change.kind == TaskChangeKind.TRANSITION]
    owners = {
        change.pk: (_member_id(change.from_value), _member_id(change.to_value))
        for change in changes
        if change.kind != TaskChangeKind.TRANSITION
    }
    with caller.elevated():
        people = names_of((one for pair in owners.values() for one in pair), TeamMember)
        actors = AppUser.objects.in_bulk({change.actor_user_id for change in changes})
    shows_accounts = caller.may_see_accounts()
    states = {change.pk: (TaskState(change.from_value), TaskState(change.to_value)) for change in moves}

    def step(change: TaskChange) -> HistoryStep:
        from_state, to_state = states.get(change.pk, (None, None))
        former, owner = owners.get(change.pk, (None, None))
        actor = actors.get(change.actor_user_id)
        return HistoryStep(
            id=change.pk,
            kind=TaskChangeKind(change.kind),
            from_state=from_state,
            to_state=to_state,
            from_owner_name=people.get(former, UNKNOWN) if former else None,
            to_owner_name=people.get(owner, UNKNOWN) if owner else None,
            reason=change.reason,
            actor_name=_actor_name(actor, shows_accounts=shows_accounts),
            occurred_at=change.occurred_at,
        )

    return [step(change) for change in changes]


def list_task_history(
    user: AppUser, task_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> Listing[HistoryStep]:
    """Newest first."""
    with reading(user, now) as caller:
        if not visible_tasks(caller).filter(pk=task_id).exists():
            raise NotFoundError("Task not found.")
        keyset = _keyset("history", caller, _HistoryOf(task_id), ("-occurred_at", "-id"))
        page = cursor_page(TaskChange.objects.filter(task_id=task_id), keyset, cursor=cursor, limit=limit)
        steps = _history_steps(caller, page.items)
        mark_read(caller, TASK, [task_id])
        return Listing(steps, page.next_cursor)


# --- Summary --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MemberCounts:
    active: int
    on_leave: int
    inactive: int
    without_login: int


@dataclass(frozen=True, slots=True)
class VolunteerCounts:
    total: int
    active: int
    on_leave: int
    case_owners: int


@dataclass(frozen=True, slots=True)
class TaskCounts:
    total: int
    open: int
    blocked: int
    overdue: int


@dataclass(frozen=True, slots=True)
class Summary:
    as_of: date
    members: MemberCounts
    volunteers: VolunteerCounts
    current_duties: int
    tasks: TaskCounts


MAX_CASE_OWNERS = 200


def list_case_owners(user: AppUser, *, now: datetime) -> list[str]:
    """The names a student's case can be given to, for those who may edit a student. They need not be able to open
    the team list, so this returns nothing else of a member."""
    with reading(user, now) as caller:
        authorize(user, Action.BENEFICIARY_EDIT, AuthorizationContext(now=now))
        with caller.elevated():
            owners = TeamMemberVolunteerRole.objects.filter(role=TeamVolunteerRole.CASE_OWNER.value)
            names = (
                TeamMember.objects.filter(
                    _member_status(TeamMemberStatus.ACTIVE, caller.today),
                    archived_at__isnull=True,
                    pk__in=owners.values("member_id"),
                )
                .order_by("name", "pk")
                .values_list("name", flat=True)
            )
            return list(names[:MAX_CASE_OWNERS])


def summary(user: AppUser, *, now: datetime) -> Summary:
    """Counts over the current records the caller may see. It names nobody, so it uses up no reading budget."""
    with reading(user, now) as caller:
        _require_team_staff(caller)
        today = caller.today
        by_status = {status: Count("pk", filter=_member_status(status, today)) for status in TeamMemberStatus}
        active, on_leave = by_status[TeamMemberStatus.ACTIVE], by_status[TeamMemberStatus.ON_LEAVE]
        members = visible_members(caller).filter(archived_at__isnull=True)
        with_roles = members.filter(pk__in=TeamMemberVolunteerRole.objects.values("member_id"))
        case_owners = TeamMemberVolunteerRole.objects.filter(role=TeamVolunteerRole.CASE_OWNER.value)
        tasks = visible_tasks(caller).filter(archived_at__isnull=True)
        return Summary(
            as_of=today,
            members=MemberCounts(
                **members.aggregate(
                    active=active,
                    on_leave=on_leave,
                    inactive=by_status[TeamMemberStatus.INACTIVE],
                    without_login=Count(
                        "pk", filter=Q(user__isnull=True) & ~_member_status(TeamMemberStatus.INACTIVE, today)
                    ),
                )
            ),
            volunteers=VolunteerCounts(
                **with_roles.aggregate(
                    total=Count("pk"),
                    active=active,
                    on_leave=on_leave,
                    case_owners=Count("pk", filter=Q(pk__in=case_owners.values("member_id"))),
                )
            ),
            current_duties=visible_duties(caller).filter(_duty_period(DutyPeriod.CURRENT, today)).count(),
            tasks=TaskCounts(
                **tasks.aggregate(
                    total=Count("pk"),
                    open=Count("pk", filter=_is_open()),
                    blocked=Count("pk", filter=Q(state=TaskState.BLOCKED.value)),
                    overdue=Count("pk", filter=_is_open() & Q(due_date__lt=today)),
                )
            ),
        )
