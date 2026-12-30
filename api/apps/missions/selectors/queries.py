"""What each programme page reads.

Every query starts from what the caller may see. Names are looked up with system rights afterwards, because a record
someone may see can name a person or a school that they may not list.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime

from django.db.models import Model, Q, QuerySet

from apps.identity.domain.policy import Action
from apps.identity.domain.roles import SensitivityTier
from apps.identity.models import AppUser
from apps.missions.domain import rules
from apps.missions.domain.enums import (
    ApprovalCategory,
    AssignmentStatus,
    EventPhase,
    EventType,
    Gate,
    PhaseCommand,
    Readiness,
)
from apps.missions.models import (
    EventParticipation,
    LogisticsItem,
    MissionTripProfile,
    OperationsPackTicket,
    PlanApproval,
    ProgrammeEvent,
    RetreatDay,
    RetreatDayAttendance,
    RetreatSession,
    ScheduleChange,
    SchoolCohortDayCount,
    SchoolVisitProfile,
    VolunteerAssignment,
)
from apps.missions.selectors.visibility import (
    covers_children,
    find_day,
    find_event,
    find_session,
    own_packs,
    reach_of,
    visible_approvals,
    visible_assignments,
    visible_days,
    visible_events,
    visible_logistics,
    visible_participations,
    visible_schedule_changes,
    visible_school_counts,
    visible_sessions,
)
from apps.missions.services.approvals import may_decide
from apps.missions.services.context import (
    ASSIGNMENT,
    EVENT,
    LOGISTICS,
    PACK,
    PARTICIPATION,
    RETREAT_DAY,
    RETREAT_SESSION,
    SCHOOL_COUNT,
    Caller,
    Target,
    acting,
    day_target,
    event_target,
    mark_read,
    names_of,
    session_targets,
)
from apps.missions.services.events import find_mission
from apps.missions.services.plan import approval_status, trip_plan
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.paging import Keyset, cursor_page
from apps.schools.models import School
from apps.teams.models import TeamMember


@dataclass(frozen=True, slots=True)
class Listing[T]:
    items: list[T]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class PageAsk:
    cursor: str | None = None
    limit: int = 50


def _page[M: Model, V](
    caller: Caller,
    rows: QuerySet[M],
    page: PageAsk,
    ordering: tuple[str, ...],
    show: Callable[[list[M]], list[V]],
    **about: object,
) -> Listing[V]:
    """A cursor works only for the person, list and filters it was made for."""
    canonical = json.dumps(about, default=str, sort_keys=True)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]
    keyset = Keyset(f"missions.{rows.model._meta.model_name}.{caller.user.pk}.{digest}", ordering)
    found = cursor_page(rows, keyset, cursor=page.cursor, limit=page.limit)
    return Listing(show(found.items), found.next_cursor)


# --- Events ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EventView:
    event: ProgrammeEvent
    owner_name: str
    can_edit: bool
    can_record: bool
    allowed_commands: list[PhaseCommand]
    completable_from: date | None


@dataclass(frozen=True, slots=True)
class VisitView:
    base: EventView
    visit: SchoolVisitProfile
    school_name: str
    contact_name: str
    can_plan_counts: bool


@dataclass(frozen=True, slots=True)
class TripView:
    base: EventView
    trip: MissionTripProfile
    us_liaison_name: str
    kenya_coordinator_name: str


@dataclass(frozen=True, slots=True)
class DecisionView:
    category: ApprovalCategory
    current: PlanApproval | None
    previous: PlanApproval | None
    can_decide: bool


@dataclass(frozen=True, slots=True)
class PlanView:
    """How far the plan of a mission trip is. Only someone who covers its activities sees it, since it tells of them."""

    readiness: Readiness
    unmet: list[Gate]
    decisions: list[DecisionView]
    retreat_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class MissionView:
    trip: TripView
    plan: PlanView | None
    can_reschedule: bool
    can_plan_counts: bool
    can_export: bool


@dataclass(frozen=True, slots=True)
class EventFilters:
    type: EventType | None = None
    phase: EventPhase | None = None
    parent_event_id: uuid.UUID | None = None
    search: str = ""
    archived: bool = False


def _event_views(caller: Caller, events: Sequence[ProgrammeEvent]) -> list[EventView]:
    with caller.elevated():
        owners = names_of((one.owner_id for one in events), TeamMember)
        trips = ProgrammeEvent.objects.in_bulk({one.parent_event_id for one in events if one.parent_event_id})
    views = []
    for event in events:
        target = event_target(event)
        can_edit = caller.may(Action.EVENT_EDIT, target)
        trip = trips.get(event.parent_event_id) if event.parent_event_id else None
        is_archived = event.archived_at is not None or (trip is not None and trip.archived_at is not None)
        views.append(
            EventView(
                event=event,
                owner_name=_name(owners, event.owner_id),
                can_edit=can_edit,
                can_record=caller.may(Action.MISSION_RECORD_ATTENDANCE, target),
                allowed_commands=_commands_for(caller, event, trip) if can_edit and not is_archived else [],
                completable_from=_completable_from(caller, event) if can_edit and not is_archived else None,
            )
        )
    return views


def _commands_for(caller: Caller, event: ProgrammeEvent, trip: ProgrammeEvent | None) -> list[PhaseCommand]:
    commands = rules.allowed_commands(EventPhase(event.phase), EventPhase(trip.phase) if trip else None)
    if event.type != EventType.MISSION_TRIP:
        return commands
    target = event_target(event)
    withheld = set()
    if not caller.may(Action.MISSION_END, target, with_children=True):
        withheld.add(PhaseCommand.CANCEL)
    if not caller.may(Action.MISSION_END, target) or not rules.is_over(
        EventType(event.type), event.ends_on, caller.today
    ):
        withheld.add(PhaseCommand.COMPLETE)
    return [command for command in commands if command not in withheld]


def _completable_from(caller: Caller, event: ProgrammeEvent) -> date | None:
    is_waiting = event.phase == EventPhase.IN_PROGRESS and not rules.is_over(
        EventType(event.type), event.ends_on, caller.today
    )
    return event.ends_on if is_waiting and caller.may(Action.MISSION_END, event_target(event)) else None


def _name(names: Mapping[uuid.UUID, str], one: uuid.UUID | None) -> str:
    return names.get(one, "") if one is not None else ""


def list_events(user: AppUser, filters: EventFilters, page: PageAsk, *, now: datetime) -> Listing[EventView]:
    """Without a parent: the events that stand on their own, and the parts of a mission trip whose trip the caller
    does not see."""
    with acting(user, now) as caller:
        visible = visible_events(caller)
        rows = _matching(visible, filters)
        if filters.parent_event_id is None:
            rows = rows.filter(
                Q(parent_event__isnull=True) | ~Q(parent_event__in=visible_events(caller).order_by().values("pk"))
            )
        found = _page(
            caller,
            rows,
            page,
            ("-created_at", "-id"),
            lambda events: _event_views(caller, events),
            **asdict(filters),
        )
        mark_read(caller, EVENT, [view.event.pk for view in found.items])
        return found


def _matching(rows: QuerySet[ProgrammeEvent], filters: EventFilters) -> QuerySet[ProgrammeEvent]:
    rows = rows.filter(archived_at__isnull=not filters.archived)
    if filters.type is not None:
        rows = rows.filter(type=filters.type.value)
    if filters.phase is not None:
        rows = rows.filter(phase=filters.phase.value)
    if filters.parent_event_id is not None:
        rows = rows.filter(parent_event_id=filters.parent_event_id)
    if filters.search:
        rows = rows.filter(Q(title__icontains=filters.search) | Q(venue__icontains=filters.search))
    return rows


def get_event(user: AppUser, event_id: uuid.UUID, *, now: datetime) -> EventView:
    with acting(user, now) as caller:
        view = _event_views(caller, [find_event(caller, event_id)])[0]
        mark_read(caller, EVENT, [event_id])
        return view


# --- Mission trips --------------------------------------------------------------------------------


def _trip_views(caller: Caller, events: Sequence[ProgrammeEvent]) -> list[TripView]:
    with caller.elevated():
        trips = MissionTripProfile.objects.in_bulk([one.pk for one in events])
        people = names_of(
            (one for trip in trips.values() for one in (trip.us_liaison_id, trip.kenya_coordinator_id)), TeamMember
        )
    return [
        TripView(
            base=base,
            trip=trips[base.event.pk],
            us_liaison_name=_name(people, trips[base.event.pk].us_liaison_id),
            kenya_coordinator_name=_name(people, trips[base.event.pk].kenya_coordinator_id),
        )
        for base in _event_views(caller, events)
    ]


def list_missions(user: AppUser, filters: EventFilters, page: PageAsk, *, now: datetime) -> Listing[TripView]:
    with acting(user, now) as caller:
        rows = _matching(visible_events(caller), filters).filter(type=EventType.MISSION_TRIP.value)
        found = _page(
            caller,
            rows,
            page,
            ("-created_at", "-id"),
            lambda events: _trip_views(caller, events),
            trips=True,
            **asdict(filters),
        )
        mark_read(caller, EVENT, [view.base.event.pk for view in found.items])
        return found


def get_mission(user: AppUser, mission_id: uuid.UUID, *, now: datetime) -> MissionView:
    with acting(user, now) as caller:
        event = find_mission(caller, mission_id)
        view = MissionView(
            trip=_trip_views(caller, [event])[0],
            plan=_plan(caller, event) if covers_children(caller, event) else None,
            can_reschedule=caller.may(Action.EVENT_EDIT, event_target(event), with_children=True),
            can_plan_counts=caller.may(Action.MISSION_EDIT_PLANNED_COUNT, event_target(event), with_children=True),
            can_export=caller.may(
                Action.MISSION_EXPORT_PACK,
                event_target(event),
                sensitivity=SensitivityTier.RESTRICTED,
                with_children=True,
            ),
        )
        mark_read(caller, EVENT, [mission_id])
        return view


def _plan(caller: Caller, event: ProgrammeEvent) -> PlanView:
    with caller.elevated():
        statuses = approval_status(event)
        plan = trip_plan(event, statuses)
        retreat_id = event.children.filter(type=EventType.RETREAT.value).values_list("pk", flat=True).first()
    return PlanView(
        readiness=rules.trip_readiness(plan),
        unmet=rules.trip_gates(plan),
        decisions=[
            DecisionView(one.category, one.current, one.previous, may_decide(caller, event, one.category))
            for one in statuses
        ],
        retreat_id=retreat_id,
    )


def list_approvals(user: AppUser, mission_id: uuid.UUID, page: PageAsk, *, now: datetime) -> Listing[PlanApproval]:
    with acting(user, now) as caller:
        find_mission(caller, mission_id)
        rows = visible_approvals(caller).filter(event_id=mission_id)
        return _page(caller, rows, page, ("-decided_at", "-id"), list, event=mission_id)


def get_approval(user: AppUser, mission_id: uuid.UUID, approval_id: uuid.UUID, *, now: datetime) -> PlanApproval:
    with acting(user, now) as caller:
        found = visible_approvals(caller).filter(event_id=mission_id, pk=approval_id).first()
        if found is None:
            raise NotFoundError("Decision not found.")
        return found


def list_schedule_changes(
    user: AppUser, mission_id: uuid.UUID, page: PageAsk, *, now: datetime
) -> Listing[ScheduleChange]:
    with acting(user, now) as caller:
        find_mission(caller, mission_id)
        rows = visible_schedule_changes(caller).filter(event_id=mission_id)
        return _page(caller, rows, page, ("-changed_at", "-id"), list, event=mission_id)


# --- School visits --------------------------------------------------------------------------------


def _visit_views(caller: Caller, events: Sequence[ProgrammeEvent]) -> list[VisitView]:
    with caller.elevated():
        visits = SchoolVisitProfile.objects.in_bulk([one.pk for one in events])
        schools = names_of((one.school_id for one in visits.values()), School)
        people = names_of((one.contact_member_id for one in visits.values()), TeamMember)
    return [
        VisitView(
            base=base,
            visit=visits[base.event.pk],
            school_name=_name(schools, visits[base.event.pk].school_id),
            contact_name=_name(people, visits[base.event.pk].contact_member_id),
            can_plan_counts=caller.may(Action.MISSION_EDIT_PLANNED_COUNT, event_target(base.event)),
        )
        for base in _event_views(caller, events)
    ]


def list_visits(
    user: AppUser, mission_id: uuid.UUID, page: PageAsk, *, archived: bool = False, now: datetime
) -> Listing[VisitView]:
    with acting(user, now) as caller:
        find_mission(caller, mission_id)
        rows = visible_events(caller).filter(
            parent_event_id=mission_id, type=EventType.SCHOOL_VISIT.value, archived_at__isnull=not archived
        )
        found = _page(
            caller,
            rows,
            page,
            ("created_at", "id"),
            lambda events: _visit_views(caller, events),
            visits=mission_id,
            archived=archived,
        )
        mark_read(caller, EVENT, [view.base.event.pk for view in found.items])
        return found


def get_visit(user: AppUser, visit_id: uuid.UUID, *, now: datetime) -> VisitView:
    with acting(user, now) as caller:
        event = find_event(caller, visit_id)
        if event.type != EventType.SCHOOL_VISIT:
            raise NotFoundError("School visit not found.")
        view = _visit_views(caller, [event])[0]
        mark_read(caller, EVENT, [visit_id])
        return view


@dataclass(frozen=True, slots=True)
class SchoolOption:
    id: uuid.UUID
    name: str


def list_school_options(user: AppUser, search: str, page: PageAsk, *, now: datetime) -> Listing[SchoolOption]:
    """Names only: whoever plans a visit chooses among all schools, also those whose own page they may not open."""
    with acting(user, now) as caller:
        caller.authorize_somewhere(Action.EVENT_EDIT)
        with caller.elevated():
            rows = School.objects.filter(archived_at__isnull=True, name__icontains=search)
            return _page(
                caller,
                rows,
                page,
                ("name", "id"),
                lambda schools: [SchoolOption(one.pk, one.name) for one in schools],
                search=search,
            )


# --- Retreats -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DayView:
    """``retreat`` is read for its heading only: someone who runs one day may not see the event itself."""

    day: RetreatDay
    retreat: ProgrammeEvent
    can_edit: bool
    can_record: bool
    can_plan_counts: bool


@dataclass(frozen=True, slots=True)
class SessionView:
    session: RetreatSession
    day: RetreatDay
    retreat: ProgrammeEvent
    owner_name: str
    can_edit: bool


def _retreats(caller: Caller, days: Iterable[RetreatDay]) -> dict[uuid.UUID, ProgrammeEvent]:
    with caller.elevated():
        return ProgrammeEvent.objects.in_bulk({day.retreat_id for day in days})


def _day_views(caller: Caller, days: Sequence[RetreatDay]) -> list[DayView]:
    retreats = _retreats(caller, days)

    def view(day: RetreatDay) -> DayView:
        target = day_target(day, retreats[day.retreat_id])
        return DayView(
            day=day,
            retreat=retreats[day.retreat_id],
            can_edit=caller.may(Action.EVENT_EDIT, target),
            can_record=caller.may(Action.MISSION_RECORD_ATTENDANCE, target),
            can_plan_counts=caller.may(Action.MISSION_EDIT_PLANNED_COUNT, target),
        )

    return [view(day) for day in days]


def list_days(user: AppUser, retreat_id: uuid.UUID, *, now: datetime) -> list[DayView]:
    """The days of a retreat that the caller may see; there are never more than three."""
    with acting(user, now) as caller:
        days = list(visible_days(caller).filter(retreat_id=retreat_id).order_by("day_number"))
        if not days:
            raise NotFoundError("Retreat not found.")
        mark_read(caller, RETREAT_DAY, [day.pk for day in days])
        return _day_views(caller, days)


def get_day(user: AppUser, day_id: uuid.UUID, *, now: datetime) -> DayView:
    with acting(user, now) as caller:
        view = _day_views(caller, [find_day(caller, day_id)])[0]
        mark_read(caller, RETREAT_DAY, [day_id])
        return view


def _session_views(caller: Caller, sessions: Sequence[RetreatSession]) -> list[SessionView]:
    with caller.elevated():
        days = RetreatDay.objects.in_bulk({one.day_id for one in sessions})
        owners = names_of((one.owner_id for one in sessions), TeamMember)
    retreats = _retreats(caller, days.values())
    views = []
    for session in sessions:
        day = days[session.day_id]
        retreat = retreats[day.retreat_id]
        views.append(
            SessionView(
                session=session,
                day=day,
                retreat=retreat,
                owner_name=_name(owners, session.owner_id),
                can_edit=caller.may(Action.EVENT_EDIT, *session_targets(session, day, retreat)),
            )
        )
    return views


def list_sessions(user: AppUser, day_id: uuid.UUID, *, now: datetime) -> list[SessionView]:
    """In the order of the day; a day holds a limited number of them."""
    with acting(user, now) as caller:
        find_day(caller, day_id)
        sessions = sorted(
            visible_sessions(caller).filter(day_id=day_id)[: rules.MAX_SESSIONS_PER_DAY],
            key=lambda one: (one.start_time is None, one.start_time or 0, one.title, one.pk),
        )
        mark_read(caller, RETREAT_SESSION, [one.pk for one in sessions])
        return _session_views(caller, sessions)


def get_session(user: AppUser, session_id: uuid.UUID, *, now: datetime) -> SessionView:
    with acting(user, now) as caller:
        view = _session_views(caller, [find_session(caller, session_id)])[0]
        mark_read(caller, RETREAT_SESSION, [session_id])
        return view


@dataclass(frozen=True, slots=True)
class AttendanceView:
    """``entry`` is None while nothing is recorded for that person on that day."""

    person: EventParticipation
    member_name: str
    entry: RetreatDayAttendance | None


def list_day_attendance(user: AppUser, day_id: uuid.UUID, page: PageAsk, *, now: datetime) -> Listing[AttendanceView]:
    """Everyone who takes part in the retreat, so whoever runs one day can record who came to it."""
    with acting(user, now) as caller:
        day = find_day(caller, day_id)

        def show(people: list[EventParticipation]) -> list[AttendanceView]:
            names = names_of((one.member_id for one in people), TeamMember)
            entries = {
                one.participation_id: one
                for one in RetreatDayAttendance.objects.filter(day=day, participation__in=people)
            }
            return [AttendanceView(one, _name(names, one.member_id), entries.get(one.pk)) for one in people]

        with caller.elevated():
            rows = EventParticipation.objects.filter(event_id=day.retreat_id)
            found = _page(caller, rows, page, ("created_at", "id"), show, day=day_id)
        mark_read(caller, PARTICIPATION, [view.person.pk for view in found.items])
        return found


@dataclass(frozen=True, slots=True)
class CountView:
    count: SchoolCohortDayCount
    school_name: str
    custodian_name: str


def _count_views(caller: Caller, counts: Sequence[SchoolCohortDayCount]) -> list[CountView]:
    with caller.elevated():
        schools = names_of((one.school_id for one in counts), School)
        people = names_of((one.custodian_id for one in counts), TeamMember)
    return [CountView(one, _name(schools, one.school_id), _name(people, one.custodian_id)) for one in counts]


def list_school_counts(user: AppUser, day_id: uuid.UUID, page: PageAsk, *, now: datetime) -> Listing[CountView]:
    with acting(user, now) as caller:
        find_day(caller, day_id)
        rows = visible_school_counts(caller).filter(day_id=day_id)
        found = _page(caller, rows, page, ("created_at", "id"), lambda counts: _count_views(caller, counts), day=day_id)
        mark_read(caller, SCHOOL_COUNT, [view.count.pk for view in found.items])
        return found


def get_school_count(user: AppUser, day_id: uuid.UUID, count_id: uuid.UUID, *, now: datetime) -> CountView:
    with acting(user, now) as caller:
        count = visible_school_counts(caller).filter(day_id=day_id, pk=count_id).first()
        if count is None:
            raise NotFoundError("Count not found.")
        mark_read(caller, SCHOOL_COUNT, [count_id])
        return _count_views(caller, [count])[0]


# --- People and logistics -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParticipantView:
    person: EventParticipation
    member_name: str


def _participant_views(caller: Caller, people: Sequence[EventParticipation]) -> list[ParticipantView]:
    with caller.elevated():
        names = names_of((one.member_id for one in people), TeamMember)
    return [ParticipantView(one, _name(names, one.member_id)) for one in people]


def list_participants(user: AppUser, event_id: uuid.UUID, page: PageAsk, *, now: datetime) -> Listing[ParticipantView]:
    with acting(user, now) as caller:
        find_event(caller, event_id)
        rows = visible_participations(caller).filter(event_id=event_id)
        found = _page(
            caller, rows, page, ("created_at", "id"), lambda people: _participant_views(caller, people), event=event_id
        )
        mark_read(caller, PARTICIPATION, [view.person.pk for view in found.items])
        return found


def get_participant(
    user: AppUser, event_id: uuid.UUID, participation_id: uuid.UUID, *, now: datetime
) -> ParticipantView:
    with acting(user, now) as caller:
        person = visible_participations(caller).filter(event_id=event_id, pk=participation_id).first()
        if person is None:
            raise NotFoundError("Participant not found.")
        mark_read(caller, PARTICIPATION, [participation_id])
        return _participant_views(caller, [person])[0]


@dataclass(frozen=True, slots=True)
class AssignmentView:
    assignment: VolunteerAssignment
    member_name: str
    place: str
    can_edit: bool


def _assignment_views(caller: Caller, assignments: Sequence[VolunteerAssignment]) -> list[AssignmentView]:
    with caller.elevated():
        names = names_of((one.member_id for one in assignments), TeamMember)
        days = RetreatDay.objects.in_bulk({one.day_id for one in assignments if one.day_id})
        sessions = RetreatSession.objects.in_bulk({one.session_id for one in assignments if one.session_id})
        events = ProgrammeEvent.objects.in_bulk({one.event_id for one in assignments})
    views = []
    for one in assignments:
        event = events[one.event_id]
        day = days.get(one.day_id) if one.day_id else None
        session = sessions.get(one.session_id) if one.session_id else None
        targets: tuple[Target, ...] = (event_target(event),)
        place = event.title
        if day is not None:
            place = f"Day {day.day_number}"
            targets = (day_target(day, event),)
            if session is not None:
                place = f"Day {day.day_number}: {session.title}"
                targets = session_targets(session, day, event)
        views.append(AssignmentView(one, _name(names, one.member_id), place, caller.may(Action.EVENT_EDIT, *targets)))
    return views


@dataclass(frozen=True, slots=True)
class AssignmentFilters:
    day_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    status: AssignmentStatus | None = None


def list_assignments(
    user: AppUser, event_id: uuid.UUID, filters: AssignmentFilters, page: PageAsk, *, now: datetime
) -> Listing[AssignmentView]:
    """Someone who runs one day of a retreat sees that day's volunteers here, though not the event itself."""
    with acting(user, now) as caller:
        rows = visible_assignments(caller).filter(event_id=event_id)
        if not _reaches(caller, event_id):
            raise NotFoundError("Event not found.")
        if filters.day_id is not None:
            rows = rows.filter(day_id=filters.day_id)
        if filters.session_id is not None:
            rows = rows.filter(session_id=filters.session_id)
        if filters.status is not None:
            rows = rows.filter(status=filters.status.value)
        found = _page(
            caller,
            rows,
            page,
            ("starts_at", "id"),
            lambda items: _assignment_views(caller, items),
            event=event_id,
            **asdict(filters),
        )
        mark_read(caller, ASSIGNMENT, [view.assignment.pk for view in found.items])
        return found


def _reaches(caller: Caller, event_id: uuid.UUID) -> bool:
    if visible_events(caller).filter(pk=event_id).exists() or visible_days(caller).filter(retreat_id=event_id).exists():
        return True
    given = reach_of(caller).sessions
    with caller.elevated():
        # Someone given one session may not read the day that says which retreat it belongs to.
        return RetreatSession.objects.filter(pk__in=given, day__retreat_id=event_id).exists()


def get_assignment(user: AppUser, assignment_id: uuid.UUID, *, now: datetime) -> AssignmentView:
    with acting(user, now) as caller:
        assignment = visible_assignments(caller).filter(pk=assignment_id).first()
        if assignment is None:
            raise NotFoundError("Assignment not found.")
        mark_read(caller, ASSIGNMENT, [assignment_id])
        return _assignment_views(caller, [assignment])[0]


@dataclass(frozen=True, slots=True)
class LogisticsView:
    item: LogisticsItem
    responsible_name: str


def _logistics_views(caller: Caller, items: Sequence[LogisticsItem]) -> list[LogisticsView]:
    with caller.elevated():
        names = names_of((one.responsible_id for one in items), TeamMember)
    return [LogisticsView(one, _name(names, one.responsible_id)) for one in items]


def list_logistics(user: AppUser, event_id: uuid.UUID, page: PageAsk, *, now: datetime) -> Listing[LogisticsView]:
    with acting(user, now) as caller:
        find_event(caller, event_id)
        rows = visible_logistics(caller).filter(event_id=event_id)
        found = _page(
            caller, rows, page, ("category", "id"), lambda items: _logistics_views(caller, items), event=event_id
        )
        mark_read(caller, LOGISTICS, [view.item.pk for view in found.items])
        return found


def get_logistics_item(user: AppUser, event_id: uuid.UUID, item_id: uuid.UUID, *, now: datetime) -> LogisticsView:
    with acting(user, now) as caller:
        item = visible_logistics(caller).filter(event_id=event_id, pk=item_id).first()
        if item is None:
            raise NotFoundError("Logistics item not found.")
        mark_read(caller, LOGISTICS, [item_id])
        return _logistics_views(caller, [item])[0]


# --- Operations packs -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PackView:
    pack: OperationsPackTicket
    is_open: bool


def list_own_packs(user: AppUser, mission_id: uuid.UUID, page: PageAsk, *, now: datetime) -> Listing[PackView]:
    with acting(user, now) as caller:
        find_mission(caller, mission_id)
        rows = own_packs(caller).filter(event_id=mission_id)
        found = _page(
            caller,
            rows,
            page,
            ("-created_at", "-id"),
            lambda packs: [PackView(one, one.is_open(now)) for one in packs],
            event=mission_id,
        )
        mark_read(caller, PACK, [view.pack.pk for view in found.items])
        return found


def get_own_pack(user: AppUser, mission_id: uuid.UUID, ticket_id: uuid.UUID, *, now: datetime) -> PackView:
    with acting(user, now) as caller:
        pack = own_packs(caller).filter(event_id=mission_id, pk=ticket_id).first()
        if pack is None:
            raise NotFoundError("Operations pack not found.")
        mark_read(caller, PACK, [ticket_id])
        return PackView(pack, pack.is_open(now))
