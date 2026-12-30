"""Rules of the programme: plain functions of the values passed in.

Everything that depends on the time takes it as an argument. Retreat days and sessions are kept in the local time
of the place where the organization works, so moving a day moves its sessions with it.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apps.missions.domain.enums import (
    ApprovalCategory,
    ApprovalOutcome,
    Attendance,
    EventPhase,
    EventType,
    Gate,
    LogisticsState,
    PhaseCommand,
    Readiness,
    ReminderKind,
    RetreatDayState,
)
from apps.missions.domain.errors import PhaseChangeError, ProgrammeClosedError, ProgrammeFixedError
from apps.platform.domain.errors import ConflictError, ValidationError

ORGANIZATION_TIME_ZONE = ZoneInfo("Africa/Nairobi")
RETREAT_DAYS = 3
MAX_TITLE = 96
MAX_VENUE = 200
MAX_OUTCOME = 1000
MAX_OBJECTIVE = 500
MAX_LABEL = 120
MAX_COUNT = 5000
MAX_SHIFT_DAYS = 365
MAX_CHANGES = 100
MAX_BUFFER_MINUTES = 240
DEFAULT_BUFFER_MINUTES = 30
# One day holds a working timetable, not an archive, so its sessions are read whole.
MAX_SESSIONS_PER_DAY = 50
MAX_VISITS = 60
MAX_LOGISTICS = 200
PACK_LIFETIME = timedelta(hours=24)

OCCURRENCE_CODE = r"[A-Z]{2,8}-\d{4}(-[A-Z0-9]{1,8})?"
# Names a list the school keeps. The fixed start and the year leave no room for a pupil's name.
ROSTER_REFERENCE = r"RST-\d{2}(\d{2})?-[A-Z0-9]{1,6}"

CLOSED_PHASES = frozenset({EventPhase.COMPLETED, EventPhase.CANCELLED})
MOVABLE_PHASES = frozenset({EventPhase.DRAFT, EventPhase.PLANNED, EventPhase.CONFIRMED})
# Types that only make sense as part of a mission trip.
CHILD_TYPES = frozenset({EventType.SCHOOL_VISIT, EventType.RETREAT})

PHASE_MOVES: Mapping[tuple[EventPhase, PhaseCommand], EventPhase] = {
    (EventPhase.DRAFT, PhaseCommand.PLAN): EventPhase.PLANNED,
    (EventPhase.DRAFT, PhaseCommand.CANCEL): EventPhase.CANCELLED,
    (EventPhase.PLANNED, PhaseCommand.CONFIRM): EventPhase.CONFIRMED,
    (EventPhase.PLANNED, PhaseCommand.CANCEL): EventPhase.CANCELLED,
    (EventPhase.CONFIRMED, PhaseCommand.PLAN): EventPhase.PLANNED,
    (EventPhase.CONFIRMED, PhaseCommand.START): EventPhase.IN_PROGRESS,
    (EventPhase.CONFIRMED, PhaseCommand.CANCEL): EventPhase.CANCELLED,
    (EventPhase.IN_PROGRESS, PhaseCommand.COMPLETE): EventPhase.COMPLETED,
    (EventPhase.IN_PROGRESS, PhaseCommand.CANCEL): EventPhase.CANCELLED,
    (EventPhase.CANCELLED, PhaseCommand.REOPEN): EventPhase.DRAFT,
}
GATED_COMMANDS = frozenset({PhaseCommand.CONFIRM, PhaseCommand.START})
ENDING_COMMANDS = frozenset({PhaseCommand.COMPLETE, PhaseCommand.CANCEL})

DAY_MOVES: Mapping[RetreatDayState, frozenset[RetreatDayState]] = {
    RetreatDayState.PLANNED: frozenset({RetreatDayState.IN_PROGRESS, RetreatDayState.CANCELLED}),
    RetreatDayState.IN_PROGRESS: frozenset({RetreatDayState.COMPLETED, RetreatDayState.CANCELLED}),
    RetreatDayState.CANCELLED: frozenset({RetreatDayState.PLANNED}),
    RetreatDayState.COMPLETED: frozenset(),
}

LOGISTICS_MOVES: Mapping[LogisticsState, frozenset[LogisticsState]] = {
    LogisticsState.DRAFT: frozenset({LogisticsState.REQUESTED, LogisticsState.CANCELLED}),
    LogisticsState.REQUESTED: frozenset({LogisticsState.DRAFT, LogisticsState.CONFIRMED, LogisticsState.CANCELLED}),
    LogisticsState.CONFIRMED: frozenset({LogisticsState.REQUESTED, LogisticsState.CANCELLED}),
    LogisticsState.CANCELLED: frozenset({LogisticsState.DRAFT}),
}

# How many days before the date each reminder goes out.
REMINDER_LEAD: Mapping[ReminderKind, int] = {
    ReminderKind.ARRIVAL: 14,
    ReminderKind.SCHOOL_VISIT: 3,
    ReminderKind.RETREAT: 7,
}
_REMINDER_HOUR = time(8)

_APPROVAL_GATES: Mapping[ApprovalCategory, Gate] = {
    ApprovalCategory.OPERATIONS: Gate.OPERATIONS_APPROVAL,
    ApprovalCategory.SCHOOL_PERMISSION: Gate.SCHOOL_PERMISSION_APPROVAL,
    ApprovalCategory.SAFEGUARDING: Gate.SAFEGUARDING_APPROVAL,
}


# --- Phases ---------------------------------------------------------------------------------------


def move_phase(phase: EventPhase, command: PhaseCommand) -> EventPhase:
    target = PHASE_MOVES.get((phase, command))
    if target is None:
        raise PhaseChangeError()
    return target


def is_closed_to_parts(root: EventPhase, command: PhaseCommand) -> bool:
    """A trip that is over still lets each part be brought to its own end. One that was called off may be reopened, so
    its parts stay as they were."""
    return root == EventPhase.CANCELLED or (root == EventPhase.COMPLETED and command == PhaseCommand.REOPEN)


def allowed_commands(phase: EventPhase, root: EventPhase | None = None) -> list[PhaseCommand]:
    """``root`` is the phase of the trip that the event is part of."""
    return [
        command
        for command in PhaseCommand
        if (phase, command) in PHASE_MOVES and not (root and is_closed_to_parts(root, command))
    ]


def is_over(kind: EventType, ends_on: date | None, today: date) -> bool:
    """Completing cannot be undone, so a mission trip waits for its last day. Parts of it may end early."""
    return kind != EventType.MISSION_TRIP or ends_on is None or today >= ends_on


def check_over(kind: EventType, ends_on: date | None, today: date) -> None:
    if not is_over(kind, ends_on, today):
        raise PhaseChangeError(f"This trip can be completed from {ends_on:%d %b %Y}, its last day.")


def may_change_finances(root: EventPhase, event: EventPhase) -> bool:
    """Work that was completed can still be paid for after the trip around it is called off."""
    return event == EventPhase.COMPLETED or EventPhase.CANCELLED not in {root, event}


def check_open(*phases: EventPhase) -> None:
    if CLOSED_PHASES.intersection(phases):
        raise ProgrammeClosedError()


def check_movable(*phases: EventPhase) -> None:
    check_open(*phases)
    if not MOVABLE_PHASES.issuperset(phases):
        raise ProgrammeFixedError()


def move_day(state: RetreatDayState, target: RetreatDayState) -> None:
    if state != target and target not in DAY_MOVES[state]:
        raise ConflictError("The retreat day cannot take that step from the state it is in.")


def move_logistics(state: LogisticsState, target: LogisticsState) -> None:
    if state != target and target not in LOGISTICS_MOVES[state]:
        raise ConflictError("The item cannot take that step from the state it is in.")


# --- Dates ----------------------------------------------------------------------------------------


def check_dates(starts_on: date | None, ends_on: date | None) -> None:
    if ends_on is not None and starts_on is None:
        raise ValidationError("Give the first day before the last one.")
    if starts_on is not None and ends_on is not None and ends_on < starts_on:
        raise ValidationError("The last day cannot be before the first one.")


def check_time_zone(name: str) -> None:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValidationError("Use the name of a time zone, such as Africa/Nairobi.") from None


def check_cycle(cycle_year: int, occurrence_code: str, starts_on: date | None) -> None:
    if int(occurrence_code.split("-")[1]) != cycle_year:
        raise ValidationError("The occurrence code must name the year of the cycle.")
    if starts_on is not None and starts_on.year != cycle_year:
        raise ValidationError("The arrival date must fall in the year of the cycle.")


def is_within(day: date, starts_on: date | None, ends_on: date | None) -> bool:
    """A trip without a date on one side leaves that side open."""
    return (starts_on is None or day >= starts_on) and (ends_on is None or day <= ends_on)


def check_within_trip(days: Iterable[date | None], starts_on: date | None, ends_on: date | None) -> None:
    if not all(day is None or is_within(day, starts_on, ends_on) for day in days):
        raise ValidationError("Visits and retreat days must fall between the arrival and the departure.")


def are_consecutive(days: Sequence[date | None]) -> bool:
    first = days[0] if days else None
    if first is None or len(days) != RETREAT_DAYS:
        return False
    return all(day is not None and (day - first).days == index for index, day in enumerate(days))


def check_consecutive(days: Sequence[date | None]) -> None:
    """Days without any date yet are fine; some with and some without are not."""
    if any(day is not None for day in days) and not are_consecutive(days):
        raise ValidationError("The three retreat days need consecutive dates.")


def moved(day: date | None, days: int) -> date | None:
    if day is None:
        return None
    try:
        return day + timedelta(days=days)
    except OverflowError:
        raise ValidationError("That is too far away.") from None


def retreat_dates(first: date) -> tuple[date, ...]:
    return tuple(day for index in range(RETREAT_DAYS) if (day := moved(first, index)) is not None)


# --- Times ----------------------------------------------------------------------------------------


def check_times(starts_at: time | None, ends_at: time | None) -> None:
    if (starts_at is None) != (ends_at is None):
        raise ValidationError("Give both the start and the end of the session, or neither.")
    if starts_at is not None and ends_at is not None and ends_at <= starts_at:
        raise ValidationError("A session must end after it starts, on the same day.")


def session_period(day: date | None, starts_at: time | None, ends_at: time | None) -> tuple[datetime, datetime] | None:
    if day is None or starts_at is None or ends_at is None:
        return None
    return (
        datetime.combine(day, starts_at, ORGANIZATION_TIME_ZONE),
        datetime.combine(day, ends_at, ORGANIZATION_TIME_ZONE),
    )


def check_period(starts_at: datetime, ends_at: datetime) -> None:
    if ends_at <= starts_at:
        raise ValidationError("An assignment must end after it starts.")


def busy_period(starts_at: datetime, ends_at: datetime, before: int, after: int) -> tuple[datetime, datetime]:
    """The time a volunteer is taken, with the minutes they need on either side. The end is free again."""
    return starts_at - timedelta(minutes=before), ends_at + timedelta(minutes=after)


def reminder_time(kind: ReminderKind, day: date) -> datetime:
    return datetime.combine(day - timedelta(days=REMINDER_LEAD[kind]), _REMINDER_HOUR, ORGANIZATION_TIME_ZONE)


# --- Attendance -----------------------------------------------------------------------------------


def roll_up(days: Collection[Attendance]) -> Attendance:
    """Someone who came on any day attended the retreat; otherwise an absence says more than an excuse."""
    for value in (Attendance.ATTENDED, Attendance.ABSENT, Attendance.EXCUSED):
        if value in days:
            return value
    return Attendance.NOT_RECORDED


def check_roster_reference(reference: str) -> None:
    if reference and not re.fullmatch(ROSTER_REFERENCE, reference):
        raise ValidationError("Use the reference of the school's own list, such as RST-27-KB, never a name.")


# --- Readiness ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DayPlan:
    number: int
    local_date: date | None
    is_cancelled: bool
    sessions: int


@dataclass(frozen=True, slots=True)
class VisitPlan:
    starts_on: date | None
    is_cancelled: bool
    is_confirmed: bool


@dataclass(frozen=True, slots=True)
class TripPlan:
    phase: EventPhase
    starts_on: date | None
    ends_on: date | None
    has_retreat: bool
    days: tuple[DayPlan, ...]
    visits: tuple[VisitPlan, ...]
    # The latest decision in each category about the plan exactly as it stands.
    approvals: Mapping[ApprovalCategory, ApprovalOutcome]


def retreat_gates(days: Sequence[DayPlan]) -> list[Gate]:
    ordered = sorted(days, key=lambda day: day.number)
    unmet = []
    if not are_consecutive([day.local_date for day in ordered]):
        unmet.append(Gate.RETREAT_DAYS_NOT_CONSECUTIVE)
    if any(not day.is_cancelled and day.sessions == 0 for day in ordered):
        unmet.append(Gate.SESSIONS_MISSING)
    return unmet


def visit_gates(visit: VisitPlan) -> list[Gate]:
    unmet = []
    if visit.starts_on is None:
        unmet.append(Gate.DATES_MISSING)
    if not visit.is_confirmed:
        unmet.append(Gate.VISIT_NOT_CONFIRMED)
    return unmet


def trip_gates(plan: TripPlan) -> list[Gate]:
    """What still stands between this plan and running it. Finished tasks play no part."""
    unmet: set[Gate] = set()
    if plan.starts_on is None or plan.ends_on is None:
        unmet.add(Gate.DATES_MISSING)
    if plan.has_retreat:
        unmet.update(retreat_gates(plan.days))
    else:
        unmet.add(Gate.RETREAT_MISSING)
    current = [visit for visit in plan.visits if not visit.is_cancelled]
    for visit in current:
        unmet.update(visit_gates(visit))
    dated = [day.local_date for day in plan.days] + [visit.starts_on for visit in current]
    if not all(day is None or is_within(day, plan.starts_on, plan.ends_on) for day in dated):
        unmet.add(Gate.OUTSIDE_TRIP)
    unmet.update(
        gate for category, gate in _APPROVAL_GATES.items() if plan.approvals.get(category) != ApprovalOutcome.APPROVED
    )
    return [gate for gate in Gate if gate in unmet]


def trip_readiness(plan: TripPlan) -> Readiness:
    if plan.phase == EventPhase.CANCELLED:
        return Readiness.CANCELLED
    if ApprovalOutcome.REJECTED in plan.approvals.values():
        return Readiness.BLOCKED
    return Readiness.REVIEW_REQUIRED if trip_gates(plan) else Readiness.READY
