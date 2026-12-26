"""Booking volunteers. Nobody is confirmed for two things at once when either needs all of their attention."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import pairwise

from django.db import IntegrityError, connection, transaction
from django.db.models import Q, QuerySet

from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.models import AppUser
from apps.missions.domain import rules
from apps.missions.domain.enums import (
    AssignmentStatus,
    EventPhase,
    RetreatDayState,
    SessionState,
    VolunteerRole,
)
from apps.missions.domain.errors import ProgrammeClosedError, ResourceConflictError
from apps.missions.models import ProgrammeEvent, RetreatDay, RetreatSession, VolunteerAssignment
from apps.missions.selectors.visibility import find_day, find_event, find_session, visible_assignments
from apps.missions.services.context import (
    ASSIGNMENT,
    Caller,
    Notice,
    Target,
    acting,
    before_locking_records,
    day_target,
    event_target,
    finish,
    hold_caller,
    hold_members,
    hold_schedules,
    session_targets,
)
from apps.missions.services.plan import HeldProgramme, hold_programme
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.records import VersionGuard, breaks

FREE = "missions_volunteer_free"
LIVE = (AssignmentStatus.PROPOSED.value, AssignmentStatus.CONFIRMED.value)
VOLUNTEER_CONFIRMED = "mission.volunteer.confirmed"
VOLUNTEER_RELEASED = "mission.volunteer.released"


@dataclass(frozen=True, slots=True)
class NewAssignment:
    """``day_id`` or ``session_id`` narrows it to part of a retreat. A session sets its own times."""

    member_id: uuid.UUID
    role: VolunteerRole
    exclusive: bool = True
    day_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    buffer_before: int = rules.DEFAULT_BUFFER_MINUTES
    buffer_after: int = rules.DEFAULT_BUFFER_MINUTES


@dataclass(frozen=True, slots=True)
class Place:
    event: ProgrammeEvent
    day: RetreatDay | None = None
    session: RetreatSession | None = None

    @property
    def targets(self) -> tuple[Target, ...]:
        if self.day is None:
            return (event_target(self.event),)
        if self.session is None:
            return (day_target(self.day, self.event),)
        return session_targets(self.session, self.day, self.event)

    def require_running(self) -> None:
        if (self.day is not None and self.day.state in {RetreatDayState.COMPLETED, RetreatDayState.CANCELLED}) or (
            self.session is not None and self.session.state == SessionState.CANCELLED
        ):
            raise ProgrammeClosedError("This day or session takes no more volunteers.")


def _place(caller: Caller, event_id: uuid.UUID, day_id: uuid.UUID | None, session_id: uuid.UUID | None) -> Place:
    """The most precise part decides who may see it: someone running one day may not see the whole retreat."""
    if session_id is not None:
        session = find_session(caller, session_id)
        with caller.elevated():
            day = RetreatDay.objects.select_related("retreat").get(pk=session.day_id)
        place = Place(day.retreat, day, session)
    elif day_id is not None:
        found = find_day(caller, day_id)
        with caller.elevated():
            place = Place(ProgrammeEvent.objects.get(pk=found.retreat_id), found)
    else:
        return Place(find_event(caller, event_id))
    if place.event.pk != event_id or (day_id is not None and place.day is not None and place.day.pk != day_id):
        raise NotFoundError("That part of the retreat was not found.")
    return place


def _period(new: NewAssignment, place: Place) -> tuple[datetime, datetime]:
    if place.session is not None and place.day is not None:
        if new.starts_at is not None or new.ends_at is not None:
            raise ValidationError("A session sets the times of its volunteers.")
        period = rules.session_period(place.day.local_date, place.session.start_time, place.session.end_time)
        if period is None:
            raise ConflictError("Give the session its date and times before booking volunteers.")
        return period
    if new.starts_at is None or new.ends_at is None:
        raise ValidationError("Say when the volunteer is needed.")
    rules.check_period(new.starts_at, new.ends_at)
    return new.starts_at, new.ends_at


def propose_volunteer(user: AppUser, event_id: uuid.UUID, new: NewAssignment, *, now: datetime) -> VolunteerAssignment:
    with acting(user, now) as caller:
        place = _place(caller, event_id, new.day_id, new.session_id)
        decision = caller.authorize(Action.EVENT_EDIT, *place.targets)
        hold_caller(caller, joining=[new.member_id])
        held = hold_programme(caller, place.event)
        held.require_open()
        # Read again: a change made just before the lock may have moved or called off the session.
        place = _place(caller, event_id, new.day_id, new.session_id)
        place.require_running()
        starts_at, ends_at = _period(new, place)
        hold_members(caller, [new.member_id])
        with caller.elevated():
            assignment = VolunteerAssignment.objects.create(
                event=held.event,
                day=place.day,
                session=place.session,
                member_id=new.member_id,
                role=new.role.value,
                exclusive=new.exclusive,
                starts_at=starts_at,
                ends_at=ends_at,
                buffer_before=new.buffer_before,
                buffer_after=new.buffer_after,
                created_at=now,
                updated_at=now,
            )
        finish(caller, decision, "mission.volunteer.propose", ASSIGNMENT, assignment.pk, _about(assignment))
        return assignment


def _about(assignment: VolunteerAssignment) -> dict[str, str]:
    return {"event_id": str(assignment.event_id), "member_id": str(assignment.member_id)}


def _hold_assignment(
    caller: Caller, assignment_id: uuid.UUID, expected: VersionGuard, *, members_too: bool
) -> tuple[PolicyDecision, HeldProgramme, Place, VolunteerAssignment]:
    seen = find_assignment(caller, assignment_id)
    place = _place(caller, seen.event_id, seen.day_id, seen.session_id)
    decision = caller.authorize(Action.EVENT_EDIT, *place.targets)
    hold_caller(caller, joining=[seen.member_id] if members_too else [])
    held = hold_programme(caller, place.event)
    place = _place(caller, seen.event_id, seen.day_id, seen.session_id)
    if members_too:
        hold_members(caller, [seen.member_id])
    hold_schedules([seen.member_id])
    with caller.elevated():
        before_locking_records("bookings")
        assignment = VolunteerAssignment.objects.select_for_update().get(pk=seen.pk)
    expected.check(assignment.version)
    return decision, held, place, assignment


def find_assignment(caller: Caller, assignment_id: uuid.UUID) -> VolunteerAssignment:
    seen = visible_assignments(caller).filter(pk=assignment_id).first()
    if seen is None:
        raise NotFoundError("Assignment not found.")
    return seen


def confirm_volunteer(
    user: AppUser, assignment_id: uuid.UUID, expected: VersionGuard, *, now: datetime
) -> VolunteerAssignment:
    with acting(user, now) as caller:
        decision, held, place, assignment = _hold_assignment(caller, assignment_id, expected, members_too=True)
        held.require_open()
        place.require_running()
        if assignment.status != AssignmentStatus.PROPOSED:
            raise ConflictError("Only a proposed volunteer can be confirmed.")
        assignment.status = AssignmentStatus.CONFIRMED.value
        _save_all(caller, [assignment], ("status",))
        finish(
            caller,
            decision,
            "mission.volunteer.confirm",
            ASSIGNMENT,
            assignment.pk,
            _about(assignment),
            notices=[_notice(VOLUNTEER_CONFIRMED, assignment)],
        )
        return assignment


def release_volunteer(
    user: AppUser, assignment_id: uuid.UUID, expected: VersionGuard, *, now: datetime
) -> VolunteerAssignment:
    with acting(user, now) as caller:
        decision, held, place, assignment = _hold_assignment(caller, assignment_id, expected, members_too=False)
        held.root.require_active()
        took_place = held.event.phase == EventPhase.COMPLETED or (
            place.day is not None and place.day.state == RetreatDayState.COMPLETED
        )
        if assignment.status == AssignmentStatus.RELEASED or took_place:
            raise ConflictError("This volunteer cannot be released any more.")
        was_confirmed = assignment.status == AssignmentStatus.CONFIRMED
        assignment.status = AssignmentStatus.RELEASED.value
        _save_all(caller, [assignment], ("status",))
        finish(
            caller,
            decision,
            "mission.volunteer.release",
            ASSIGNMENT,
            assignment.pk,
            _about(assignment),
            notices=[_notice(VOLUNTEER_RELEASED, assignment)] if was_confirmed else [],
        )
        return assignment


def _notice(event_type: str, assignment: VolunteerAssignment) -> Notice:
    return Notice(event_type, {"assignment_id": str(assignment.pk), "member_id": str(assignment.member_id)})


# --- Following the programme ----------------------------------------------------------------------


@dataclass(slots=True)
class Moves:
    """How many days each event and retreat day moved, and which sessions have other times."""

    events: dict[uuid.UUID, int] = field(default_factory=dict)
    days: dict[uuid.UUID, int] = field(default_factory=dict)
    sessions: set[uuid.UUID] = field(default_factory=set)


def _live(where: Q) -> list[VolunteerAssignment]:
    """Locks the schedules of the people first, and their bookings after."""
    found = VolunteerAssignment.objects.filter(where, status__in=LIVE)
    hold_schedules(found.values_list("member_id", flat=True))
    before_locking_records("bookings")
    return list(found.select_for_update(of=("self",)).select_related("session", "day").order_by("pk"))


def rebook(caller: Caller, moves: Moves) -> None:
    """Move bookings with the part of the programme they belong to, or refuse the whole move. The caller holds the
    root, so no booking joins or leaves the programme meanwhile."""
    with caller.elevated():
        affected = _live(
            Q(day__isnull=True, event_id__in=moves.events) | Q(day_id__in=moves.days) | Q(session_id__in=moves.sessions)
        )
        moved = [one for one in affected if _follow(one, moves)]
        _save_all(caller, moved, ("starts_at", "ends_at"))


def _follow(assignment: VolunteerAssignment, moves: Moves) -> bool:
    before = (assignment.starts_at, assignment.ends_at)
    if assignment.session is not None and assignment.day is not None:
        period = rules.session_period(
            assignment.day.local_date, assignment.session.start_time, assignment.session.end_time
        )
        if period is None:
            raise ConflictError("Release the volunteers of this session before removing its times.")
        assignment.starts_at, assignment.ends_at = period
    else:
        by = moves.days.get(assignment.day_id, 0) if assignment.day_id else moves.events.get(assignment.event_id, 0)
        assignment.starts_at += timedelta(days=by)
        assignment.ends_at += timedelta(days=by)
    return before != (assignment.starts_at, assignment.ends_at)


def release_all(caller: Caller, where: Q) -> int:
    """Free the volunteers of something that was called off or put away. Whoever served at a part that took place
    stays on record."""
    took_place = Q(event__phase=EventPhase.COMPLETED.value) | Q(day__isnull=False, day__state=RetreatDayState.COMPLETED)
    with caller.elevated():
        live = _live(where & ~took_place)
        for assignment in live:
            assignment.status = AssignmentStatus.RELEASED.value
        _save_all(caller, live, ("status",))
    return len(live)


def _judge_overlaps(*, at_once: bool) -> None:
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        if at_once:
            cursor.execute("SET CONSTRAINTS missions_volunteer_free IMMEDIATE")
        else:
            cursor.execute("SET CONSTRAINTS missions_volunteer_free DEFERRED")


def _save_all(caller: Caller, assignments: Iterable[VolunteerAssignment], fields: tuple[str, ...]) -> None:
    """Bookings of one person may cross each other on the way, so the overlap is judged once all have moved."""
    changed = list(assignments)
    if not changed:
        return
    try:
        with caller.elevated(), transaction.atomic():
            _judge_overlaps(at_once=False)
            for assignment in changed:
                assignment.save_revision(fields, caller.now)
            _check_free({one.member_id for one in changed if one.status == AssignmentStatus.CONFIRMED})
            _judge_overlaps(at_once=True)
    except IntegrityError as error:
        if breaks(error, FREE):
            raise ResourceConflictError() from None
        raise


def _check_free(member_ids: set[uuid.UUID]) -> None:
    busy: Mapping[uuid.UUID, list[tuple[datetime, datetime]]] = defaultdict(list)
    booked: QuerySet[VolunteerAssignment] = VolunteerAssignment.objects.filter(
        member__in=member_ids, status=AssignmentStatus.CONFIRMED.value, exclusive=True
    )
    for one in booked:
        busy[one.member_id].append(rules.busy_period(one.starts_at, one.ends_at, one.buffer_before, one.buffer_after))
    for periods in busy.values():
        periods.sort()
        if any(later[0] < earlier[1] for earlier, later in pairwise(periods)):
            raise ResourceConflictError()
