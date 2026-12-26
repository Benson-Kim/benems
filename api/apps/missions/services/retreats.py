"""The retreat of a mission trip: its three days, their sessions, and who and how many came."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from django.db.models import Q

from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.identity.services.scopes import register_record_scope, rename_record_scope
from apps.missions.domain import rules
from apps.missions.domain.enums import (
    Attendance,
    EventPhase,
    EventType,
    RetreatDayState,
    ScheduleField,
    ScheduleSubject,
    SessionState,
)
from apps.missions.domain.errors import AlreadyThereError, ProgrammeClosedError, RetreatExistsError
from apps.missions.models import (
    EventParticipation,
    ProgrammeEvent,
    RetreatDay,
    RetreatDayAttendance,
    RetreatSession,
    SchoolCohortDayCount,
)
from apps.missions.selectors.visibility import find_day, find_session
from apps.missions.services.context import (
    EVENT,
    RETREAT_DAY,
    RETREAT_SESSION,
    SCHOOL_COUNT,
    Caller,
    ProgrammeStep,
    acting,
    before_locking,
    before_locking_records,
    day_target,
    finish,
    hold_caller,
    hold_members,
    hold_people,
    named,
    session_targets,
)
from apps.missions.services.events import NewEvent, about_new, add_event, begin_part, check_new, find_mission, register
from apps.missions.services.plan import HeldProgramme, changing_plan, check_programme_dates, hold_programme
from apps.missions.services.visits import active_school
from apps.missions.services.volunteers import Moves, rebook, release_all
from apps.platform.domain.errors import ConflictError, NotFoundError, PreconditionFailedError, ValidationError
from apps.platform.domain.text import normalize_label
from apps.platform.records import VersionGuard

SESSION_TAKEN = "That day already has a session with this title."


# --- Creating the retreat -------------------------------------------------------------------------


def create_retreat(
    user: AppUser,
    mission_id: uuid.UUID,
    expected: VersionGuard,
    *,
    title: str = "Retreat",
    first_date: date | None = None,
    venue: str = "",
    owner_id: uuid.UUID | None = None,
    now: datetime,
) -> ProgrammeEvent:
    """The retreat and its three days come into being together, on consecutive dates."""
    dates = rules.retreat_dates(first_date) if first_date else (None,) * rules.RETREAT_DAYS
    new = NewEvent(
        type=EventType.RETREAT, title=title, owner_id=owner_id, starts_on=dates[0], ends_on=dates[-1], venue=venue
    )
    check_new(new)
    with acting(user, now) as caller:
        _refuse_second(caller, mission_id)
        part = begin_part(caller, mission_id, normalize_label(title), named(owner_id), expected=expected)
        _refuse_second(caller, mission_id)
        with changing_plan(caller, part.root):
            retreat = add_event(caller, part.node, new, part.root)
            for number, local_date in enumerate(dates, start=1):
                # The caller's account is held already, and may since have gained access under the retreat's name.
                node = register_record_scope(
                    ScopeType.RETREAT_DAY, f"Day {number}", parent_id=retreat.pk, created_by=user, now=now
                )
                RetreatDay.objects.create(
                    id=node.pk,
                    retreat=retreat,
                    day_number=number,
                    local_date=local_date,
                    venue=venue,
                    created_at=now,
                    updated_at=now,
                )
            check_programme_dates(part.root)
        finish(caller, part.decision, "event.create", EVENT, retreat.pk, about_new(retreat, part.node))
        return retreat


def _refuse_second(caller: Caller, mission_id: uuid.UUID) -> None:
    """Asked before the name is registered, for a clear answer, and again while the mission is held."""
    find_mission(caller, mission_id)
    with caller.elevated():
        if ProgrammeEvent.objects.filter(parent_event_id=mission_id, type=EventType.RETREAT.value).exists():
            raise RetreatExistsError()


# --- Holding one day ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class HeldDay:
    decision: PolicyDecision
    programme: HeldProgramme
    day: RetreatDay

    def require_open(self) -> None:
        self.programme.require_open()
        if self.day.state == RetreatDayState.COMPLETED:
            raise ProgrammeClosedError("A completed day cannot be changed.")

    def require_countable(self) -> None:
        """What happened can be written down until the retreat is archived, also after it is over."""
        self.programme.root.require_active()
        self.programme.event.require_active()
        if (
            self.day.state == RetreatDayState.CANCELLED
            or self.programme.event.phase == EventPhase.CANCELLED
            or self.programme.root.phase == EventPhase.CANCELLED
        ):
            raise ProgrammeClosedError("Nothing is recorded for a cancelled day.")


def _retreat_of(caller: Caller, day: RetreatDay) -> ProgrammeEvent:
    with caller.elevated():
        return ProgrammeEvent.objects.get(pk=day.retreat_id)


def _hold_day(
    caller: Caller, retreat: ProgrammeEvent, day_id: uuid.UUID, decision: PolicyDecision, expected: VersionGuard | None
) -> HeldDay:
    programme = hold_programme(caller, retreat)
    with caller.elevated():
        before_locking(ProgrammeStep.DAY, day_id)
        day = RetreatDay.objects.select_for_update(no_key=True).get(pk=day_id)
    if expected is not None:
        expected.check(day.version)
    return HeldDay(decision, programme, day)


def _begin_day(
    caller: Caller,
    day_id: uuid.UUID,
    actions: Iterable[Action],
    *,
    expected: VersionGuard | None = None,
    joining: Iterable[uuid.UUID] = (),
) -> HeldDay:
    seen = find_day(caller, day_id)
    retreat = _retreat_of(caller, seen)
    decision = caller.authorize_each(actions, day_target(seen, retreat))
    hold_caller(caller, joining=joining)
    return _hold_day(caller, retreat, day_id, decision, expected)


def update_day(
    user: AppUser,
    day_id: uuid.UUID,
    expected: VersionGuard,
    *,
    venue: str | None = None,
    state: RetreatDayState | None = None,
    now: datetime,
) -> RetreatDay:
    """Its date moves only with the programme, because the three days follow each other."""
    with acting(user, now) as caller:
        held = _begin_day(caller, day_id, [Action.EVENT_EDIT], expected=expected)
        held.require_open()
        day = held.day
        values: dict[str, object] = {}
        if venue is not None:
            values["venue"] = venue
        if state is not None:
            rules.move_day(RetreatDayState(day.state), state)
            values["state"] = state.value
        with changing_plan(caller, held.programme.root):
            changed = day.apply(values)
            if changed:
                day.save_revision(changed, now)
            if "state" in changed and state == RetreatDayState.CANCELLED:
                release_all(caller, Q(day=day))
        finish(caller, held.decision, "retreat.day.update", RETREAT_DAY, day.pk, {"fields": sorted(changed)})
        return day


# --- Sessions -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NewSession:
    title: str
    objective: str = ""
    start_time: time | None = None
    end_time: time | None = None
    owner_id: uuid.UUID | None = None


def _session_name(day: RetreatDay, title: str) -> str:
    return f"Day {day.day_number}: {title}"


def create_session(user: AppUser, day_id: uuid.UUID, new: NewSession, *, now: datetime) -> RetreatSession:
    rules.check_times(new.start_time, new.end_time)
    title = normalize_label(new.title)
    with acting(user, now) as caller:
        seen = find_day(caller, day_id)
        retreat = _retreat_of(caller, seen)
        decision = caller.authorize(Action.EVENT_EDIT, day_target(seen, retreat))
        people = named(new.owner_id)
        hold_people(people)
        node = register(
            caller, ScopeType.RETREAT_SESSION, _session_name(seen, title), parent_id=retreat.pk, taken=SESSION_TAKEN
        )
        held = _hold_day(caller, retreat, day_id, decision, None)
        held.require_open()
        if held.day.state == RetreatDayState.CANCELLED:
            raise ProgrammeClosedError("A cancelled day takes no sessions.")
        hold_members(caller, people)
        with changing_plan(caller, held.programme.root):
            if RetreatSession.objects.filter(day=held.day).count() >= rules.MAX_SESSIONS_PER_DAY:
                raise ConflictError(f"A day has at most {rules.MAX_SESSIONS_PER_DAY} sessions.")
            session = RetreatSession.objects.create(
                id=node.pk,
                day=held.day,
                title=title,
                objective=new.objective,
                start_time=new.start_time,
                end_time=new.end_time,
                owner_id=new.owner_id,
                created_at=now,
                updated_at=now,
            )
        finish(caller, decision, "retreat.session.create", RETREAT_SESSION, session.pk, {"day_id": str(day_id)})
        return session


_TIMES = {"start_time": ScheduleField.START_TIME, "end_time": ScheduleField.END_TIME}


def update_session(
    user: AppUser, session_id: uuid.UUID, changes: Mapping[str, Any], expected: VersionGuard, *, now: datetime
) -> RetreatSession:
    with acting(user, now) as caller:
        seen = find_session(caller, session_id)
        with caller.elevated():
            seen_day = RetreatDay.objects.get(pk=seen.day_id)
        retreat = _retreat_of(caller, seen_day)
        decision = caller.authorize(Action.EVENT_EDIT, *session_targets(seen, seen_day, retreat))
        people = named(changes.get("owner_id"))
        values = dict(changes)
        if "title" in values:
            values["title"] = normalize_label(values["title"])
        if values.get("title", seen.title) == seen.title:
            hold_caller(caller, joining=people)
        else:
            hold_people(people)
            with caller.elevated():
                _rename_session(caller, seen, _session_name(seen_day, values["title"]))
        held = _hold_day(caller, retreat, seen.day_id, decision, None)
        held.require_open()
        with caller.elevated():
            before_locking(ProgrammeStep.SESSION, seen.pk)
            session = RetreatSession.objects.select_for_update(no_key=True).get(pk=seen.pk)
        expected.check(session.version)
        hold_members(caller, people)
        with changing_plan(caller, held.programme.root) as change:
            before = {name: getattr(session, name) for name in _TIMES}
            changed = session.apply(values)
            rules.check_times(session.start_time, session.end_time)
            if changed:
                session.save_revision(changed, now)
            for name, label in _TIMES.items():
                change.note(ScheduleSubject.RETREAT_SESSION, session.pk, label, before[name], getattr(session, name))
            if "state" in changed and session.state == SessionState.CANCELLED:
                release_all(caller, Q(session=session))
            if _TIMES.keys() & set(changed):
                rebook(caller, Moves(sessions={session.pk}))
        finish(
            caller,
            decision,
            "retreat.session.update",
            RETREAT_SESSION,
            session.pk,
            {"fields": sorted("owner" if name == "owner_id" else name for name in changed)},
        )
        return session


def _rename_session(caller: Caller, session: RetreatSession, name: str) -> None:
    try:
        rename_record_scope(session.pk, name, actor=caller.user, now=caller.now)
    except ConflictError:
        raise AlreadyThereError(SESSION_TAKEN) from None


# --- Attendance -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AttendanceEntry:
    """``version`` is that of the entry the caller saw, or None when there was none yet."""

    participation_id: uuid.UUID
    attendance: Attendance
    version: int | None = None


def record_day_attendance(
    user: AppUser, day_id: uuid.UUID, entries: Iterable[AttendanceEntry], *, now: datetime
) -> RetreatDay:
    """Attendance at the retreat as a whole follows from its days. The plan stays as it was approved."""
    wanted = {entry.participation_id: entry for entry in entries}
    with acting(user, now) as caller:
        held = _begin_day(caller, day_id, [Action.MISSION_RECORD_ATTENDANCE])
        held.require_countable()
        with caller.elevated():
            before_locking_records("attendance")
            people = {
                one.pk: one
                for one in EventParticipation.objects.select_for_update(no_key=True)
                .filter(event=held.programme.event, pk__in=wanted)
                .order_by("pk")
            }
            if len(people) != len(wanted):
                raise NotFoundError("Someone on the list does not take part in this retreat.")
            stored = {
                one.participation_id: one
                for one in RetreatDayAttendance.objects.select_for_update()
                .filter(day=held.day, participation__in=people)
                .order_by("pk")
            }
            changed = [one for one in people.values() if _record(held.day, one, wanted[one.pk], stored, now)]
            _roll_up(changed, now)
        finish(caller, held.decision, "retreat.day.attendance", RETREAT_DAY, held.day.pk, {"recorded": len(changed)})
        return held.day


def _record(
    day: RetreatDay,
    person: EventParticipation,
    entry: AttendanceEntry,
    stored: Mapping[uuid.UUID, RetreatDayAttendance],
    now: datetime,
) -> bool:
    row = stored.get(person.pk)
    if entry.version != (row.version if row else None):
        raise PreconditionFailedError()
    if row is None:
        RetreatDayAttendance.objects.create(
            day=day, participation=person, attendance=entry.attendance.value, created_at=now, updated_at=now
        )
        return True
    if row.attendance == entry.attendance:
        return False
    row.attendance = entry.attendance.value
    row.save_revision(("attendance",), now)
    return True


def _roll_up(people: Iterable[EventParticipation], now: datetime) -> None:
    for person in people:
        days = RetreatDayAttendance.objects.filter(participation=person).values_list("attendance", flat=True)
        total = rules.roll_up([Attendance(value) for value in days])
        if person.attendance != total:
            person.attendance = total.value
            person.save_revision(("attendance",), now)


# --- School counts --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NewSchoolCount:
    school_id: uuid.UUID
    planned_count: int | None = None
    custodian_id: uuid.UUID | None = None
    roster_reference: str = ""


def add_school_count(user: AppUser, day_id: uuid.UUID, new: NewSchoolCount, *, now: datetime) -> SchoolCohortDayCount:
    rules.check_roster_reference(new.roster_reference)
    with acting(user, now) as caller:
        people = named(new.custodian_id)
        held = _begin_day(caller, day_id, [Action.MISSION_EDIT_PLANNED_COUNT], joining=people)
        held.require_open()
        school = active_school(caller, new.school_id)
        hold_members(caller, people)
        with changing_plan(caller, held.programme.root):
            if SchoolCohortDayCount.objects.filter(day=held.day, school=school).exists():
                raise AlreadyThereError("That school is already counted on this day.")
            count = SchoolCohortDayCount.objects.create(
                day=held.day,
                school=school,
                planned_count=new.planned_count,
                custodian_id=new.custodian_id,
                roster_reference=new.roster_reference,
                created_at=now,
                updated_at=now,
            )
        finish(caller, held.decision, "retreat.count.create", SCHOOL_COUNT, count.pk, {"day_id": str(day_id)})
        return count


def update_school_count(
    user: AppUser,
    day_id: uuid.UUID,
    count_id: uuid.UUID,
    changes: Mapping[str, Any],
    expected: VersionGuard,
    *,
    now: datetime,
) -> SchoolCohortDayCount:
    """Whoever counts the pupils who came need not be allowed to change how many were planned."""
    if "roster_reference" in changes:
        rules.check_roster_reference(changes["roster_reference"])
    if not changes:
        raise ValidationError("Send at least one field to change.")
    actions = [
        Action.MISSION_RECORD_ATTENDANCE if name == "actual_count" else Action.MISSION_EDIT_PLANNED_COUNT
        for name in changes
    ]
    with acting(user, now) as caller:
        people = named(changes.get("custodian_id"))
        held = _begin_day(caller, day_id, actions, joining=people)
        if set(changes) == {"actual_count"}:
            held.require_countable()
        else:
            held.require_open()
        hold_members(caller, people)
        with changing_plan(caller, held.programme.root):
            before_locking_records("school counts")
            count = SchoolCohortDayCount.objects.select_for_update().filter(day=held.day, pk=count_id).first()
            if count is None:
                raise NotFoundError("Count not found.")
            expected.check(count.version)
            changed = count.apply(changes)
            if changed:
                count.save_revision(changed, now)
        finish(
            caller,
            held.decision,
            "retreat.count.update",
            SCHOOL_COUNT,
            count.pk,
            {"fields": sorted("custodian" if name == "custodian_id" else name for name in changed)},
        )
        return count
