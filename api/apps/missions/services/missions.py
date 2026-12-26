"""Mission trips: creating one, changing its details and moving its whole programme."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

from django.db import IntegrityError, transaction

from apps.identity.domain.policy import Action
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.missions.domain import rules
from apps.missions.domain.enums import (
    EventPhase,
    EventType,
    RetreatDayState,
    ScheduleField,
    ScheduleSubject,
    SessionState,
)
from apps.missions.domain.errors import CycleTakenError, ProgrammeClosedError, ProgrammeFixedError
from apps.missions.models import MissionTripProfile, ProgrammeEvent, RetreatDay, RetreatSession
from apps.missions.services.context import (
    EVENT,
    Caller,
    Notice,
    ProgrammeStep,
    acting,
    before_locking,
    event_target,
    finish,
    hold_caller,
    hold_members,
    hold_people,
    named,
)
from apps.missions.services.events import (
    NewEvent,
    about_new,
    add_event,
    change_event,
    check_new,
    find_mission,
    register,
)
from apps.missions.services.plan import (
    PlanChange,
    changing_plan,
    check_programme_dates,
    hold_programme,
)
from apps.missions.services.volunteers import Moves, rebook
from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.domain.text import normalize_label
from apps.platform.records import ExpectedVersion, VersionGuard, breaks

RESCHEDULED = "mission.rescheduled"
_DETAILS = ("cycle_label", "us_liaison_id", "kenya_coordinator_id")


@dataclass(frozen=True, slots=True)
class NewMission:
    event: NewEvent
    occurrence_code: str
    cycle_label: str
    cycle_year: int
    us_liaison_id: uuid.UUID | None = None
    kenya_coordinator_id: uuid.UUID | None = None


def create_mission(user: AppUser, new: NewMission, *, now: datetime) -> ProgrammeEvent:
    check_new(new.event)
    rules.check_cycle(new.cycle_year, new.occurrence_code, new.event.starts_on)
    with acting(user, now) as caller:
        decision = caller.authorize(Action.EVENT_EDIT)
        people = named(new.event.owner_id, new.us_liaison_id, new.kenya_coordinator_id)
        hold_people(people)
        node = register(caller, ScopeType.EVENT, normalize_label(new.event.title))
        hold_members(caller, people)
        with caller.elevated():
            event = add_event(caller, node, new.event)
            try:
                with transaction.atomic():
                    MissionTripProfile.objects.create(
                        event=event,
                        occurrence_code=new.occurrence_code,
                        cycle_label=normalize_label(new.cycle_label),
                        cycle_year=new.cycle_year,
                        us_liaison_id=new.us_liaison_id,
                        kenya_coordinator_id=new.kenya_coordinator_id,
                    )
            except IntegrityError as error:
                if breaks(error, "occurrence_code") or breaks(error, "cycle_year"):
                    raise CycleTakenError() from None
                raise
        # Its reminders are the first of its plan, which nothing has changed yet.
        with changing_plan(caller, event) as change:
            change.start()
        finish(caller, decision, "mission.create", EVENT, event.pk, about_new(event, node))
        return event


def _change_details(caller: Caller, event: ProgrammeEvent, changes: Mapping[str, Any]) -> list[str]:
    values = {name: changes[name] for name in _DETAILS if name in changes}
    if "cycle_label" in values:
        values["cycle_label"] = normalize_label(values["cycle_label"])
    changed = [name for name, value in values.items() if getattr(event.trip, name) != value]
    for name in changed:
        setattr(event.trip, name, values[name])
    if changed:
        event.trip.save(update_fields=changed)
    return changed


def update_mission(
    user: AppUser, mission_id: uuid.UUID, changes: Mapping[str, Any], expected: VersionGuard, *, now: datetime
) -> ProgrammeEvent:
    return change_event(
        user, mission_id, changes, expected, now=now, of_type=EventType.MISSION_TRIP, details=_change_details
    )


# --- Moving the programme -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Move:
    """New dates or times for one part of the programme, whose version the caller has seen. ``values`` holds only
    what moves: starts_on and ends_on, local_date, or start_time and end_time."""

    kind: ScheduleSubject
    subject_id: uuid.UUID
    version: int
    values: Mapping[str, date | time | None]


_MOVES: Mapping[ScheduleSubject, Mapping[str, ScheduleField]] = {
    ScheduleSubject.EVENT: {"starts_on": ScheduleField.STARTS_ON, "ends_on": ScheduleField.ENDS_ON},
    ScheduleSubject.RETREAT_DAY: {"local_date": ScheduleField.LOCAL_DATE},
    ScheduleSubject.RETREAT_SESSION: {"start_time": ScheduleField.START_TIME, "end_time": ScheduleField.END_TIME},
}


@dataclass(slots=True)
class _Timetable:
    """Every part of one programme, locked, in the order the locks are taken."""

    root: ProgrammeEvent
    children: list[ProgrammeEvent]
    days: list[RetreatDay]
    sessions: list[RetreatSession]
    changed: dict[uuid.UUID, tuple[Any, set[str]]] = field(default_factory=dict)

    @classmethod
    def hold(cls, root: ProgrammeEvent) -> _Timetable:
        """Needs system rights. The caller holds the root."""
        children = ProgrammeEvent.objects.filter(parent_event=root, archived_at__isnull=True)
        days = RetreatDay.objects.filter(retreat__parent_event=root)
        sessions = RetreatSession.objects.filter(day__retreat__parent_event=root)
        before_locking(ProgrammeStep.EVENT)
        held_children = list(children.select_for_update(no_key=True, of=("self",)).order_by("pk"))
        before_locking(ProgrammeStep.DAY)
        held_days = list(days.select_for_update(no_key=True, of=("self",)).order_by("pk"))
        before_locking(ProgrammeStep.SESSION)
        held_sessions = list(sessions.select_for_update(no_key=True, of=("self",)).order_by("pk"))
        return cls(root, held_children, held_days, held_sessions)

    def part(self, kind: ScheduleSubject, subject_id: uuid.UUID) -> Any:
        parts: Mapping[ScheduleSubject, Iterable[Any]] = {
            ScheduleSubject.EVENT: [self.root, *self.children],
            ScheduleSubject.RETREAT_DAY: self.days,
            ScheduleSubject.RETREAT_SESSION: self.sessions,
        }
        found = next((one for one in parts[kind] if one.pk == subject_id), None)
        if found is None:
            raise NotFoundError("That part of the programme was not found.")
        return found

    @property
    def retreat(self) -> ProgrammeEvent | None:
        return next((one for one in self.children if one.type == EventType.RETREAT), None)

    def set(self, change: PlanChange, kind: ScheduleSubject, part: Any, name: str, value: Any) -> None:
        before = getattr(part, name)
        if before == value:
            return
        change.note(kind, part.pk, _MOVES[kind][name], before, value)
        setattr(part, name, value)
        self.changed.setdefault(part.pk, (part, set()))[1].add(name)

    def save(self, now: datetime) -> None:
        for part, names in self.changed.values():
            part.save_revision(sorted(names), now)


def _require_movable(event: ProgrammeEvent) -> None:
    rules.check_movable(EventPhase(event.phase))


def _shift(table: _Timetable, change: PlanChange, days: int) -> None:
    """What is finished or called off keeps the dates it had; what is under way stops the move."""
    for event in [table.root, *table.children]:
        if event.phase in rules.CLOSED_PHASES:
            continue
        _require_movable(event)
        for name in ("starts_on", "ends_on"):
            table.set(change, ScheduleSubject.EVENT, event, name, rules.moved(getattr(event, name), days))
    if table.retreat is not None and table.retreat.phase not in rules.CLOSED_PHASES:
        for day in table.days:
            _require_day_movable(day)
            table.set(change, ScheduleSubject.RETREAT_DAY, day, "local_date", rules.moved(day.local_date, days))


def _require_day_movable(day: RetreatDay) -> None:
    if day.state in {RetreatDayState.IN_PROGRESS, RetreatDayState.COMPLETED}:
        raise ProgrammeFixedError()


def _apply(table: _Timetable, change: PlanChange, moves: Iterable[Move]) -> None:
    for move in moves:
        part = table.part(move.kind, move.subject_id)
        ExpectedVersion(move.version).check(part.version)
        if move.kind == ScheduleSubject.EVENT:
            _require_movable(part)
            if part.type == EventType.RETREAT:
                raise ValidationError("A retreat takes its dates from its days. Move the days instead.")
        else:
            if table.retreat is None:
                raise ProgrammeClosedError()
            _require_movable(table.retreat)
            day_id = part.day_id if move.kind == ScheduleSubject.RETREAT_SESSION else part.pk
            _require_day_movable(table.part(ScheduleSubject.RETREAT_DAY, day_id))
            if move.kind == ScheduleSubject.RETREAT_SESSION and part.state == SessionState.CANCELLED:
                raise ProgrammeClosedError("A cancelled session has no times to change.")
        for name, value in move.values.items():
            if name not in _MOVES[move.kind]:
                raise ValidationError(f"{name} does not belong to that part of the programme.")
            table.set(change, move.kind, part, name, value)


def _check(table: _Timetable, change: PlanChange) -> None:
    for event in table.children:
        rules.check_dates(event.starts_on, event.ends_on)
    for session in table.sessions:
        rules.check_times(session.start_time, session.end_time)
    if table.retreat is not None and table.days:
        dates = [day.local_date for day in sorted(table.days, key=lambda day: day.day_number)]
        rules.check_consecutive(dates)
        table.set(change, ScheduleSubject.EVENT, table.retreat, "starts_on", dates[0])
        table.set(change, ScheduleSubject.EVENT, table.retreat, "ends_on", dates[-1])


def _between(before: date | None, after: date | None) -> int:
    return (after - before).days if before is not None and after is not None else 0


def reschedule_mission(
    user: AppUser,
    mission_id: uuid.UUID,
    expected: VersionGuard,
    *,
    shift_days: int | None = None,
    moves: Iterable[Move] = (),
    now: datetime,
) -> ProgrammeEvent:
    """Move everything by some days, or the named parts to new dates and times. All of it moves or none of it does:
    a stale version, a date out of bounds or a volunteer who is not free refuses the whole request."""
    chosen = list(moves)
    if (shift_days is None) == (not chosen):
        raise ValidationError("Send either shift_days or changes.")
    if shift_days == 0 or abs(shift_days or 0) > rules.MAX_SHIFT_DAYS:
        raise ValidationError(f"Move the programme by 1 to {rules.MAX_SHIFT_DAYS} days, forward or back.")
    if len(chosen) > rules.MAX_CHANGES or len({(one.kind, one.subject_id) for one in chosen}) != len(chosen):
        raise ValidationError(f"Name each part once, and at most {rules.MAX_CHANGES} of them.")
    with acting(user, now) as caller:
        seen = find_mission(caller, mission_id)
        decision = caller.authorize(Action.EVENT_EDIT, event_target(seen), with_children=True)
        hold_caller(caller)
        held = hold_programme(caller, seen, expected)
        held.require_movable()
        with changing_plan(caller, held.root) as change:
            table = _Timetable.hold(held.root)
            events_before = {one.pk: one.starts_on for one in [table.root, *table.children]}
            days_before = {one.pk: one.local_date for one in table.days}
            if shift_days is not None:
                _shift(table, change, shift_days)
            else:
                _apply(table, change, chosen)
            _check(table, change)
            table.save(now)
            check_programme_dates(held.root)
            retimed = {one.pk for one in table.sessions if one.pk in table.changed}
            rebook(
                caller,
                Moves(
                    events={
                        one.pk: _between(events_before[one.pk], one.starts_on)
                        for one in [table.root, *table.children]
                        if one.pk in table.changed
                    },
                    days={
                        one.pk: _between(days_before[one.pk], one.local_date)
                        for one in table.days
                        if one.pk in table.changed
                    },
                    sessions=retimed,
                ),
            )
        finish(
            caller,
            decision,
            "mission.reschedule",
            EVENT,
            held.root.pk,
            {"revision": held.root.programme_revision, "moved": len(table.changed), "shift_days": shift_days or 0},
            notices=[
                Notice(RESCHEDULED, {"event_id": str(held.root.pk), "revision": str(held.root.programme_revision)})
            ]
            if table.changed
            else [],
        )
        return held.root
