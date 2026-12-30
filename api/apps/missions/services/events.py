"""Creating, changing, moving and archiving events, whatever their type."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from django.db.models import Q

from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.identity.services.scopes import register_record_scope, rename_record_scope
from apps.missions.domain import rules
from apps.missions.domain.enums import (
    EventPhase,
    EventType,
    Gate,
    PhaseCommand,
    ScheduleField,
    ScheduleSubject,
)
from apps.missions.domain.errors import AlreadyThereError, NotReadyError, PhaseChangeError
from apps.missions.models import ProgrammeEvent, RetreatDay
from apps.missions.selectors.visibility import find_event
from apps.missions.services.context import (
    EVENT,
    Caller,
    acting,
    event_target,
    finish,
    hold_caller,
    hold_members,
    hold_people,
    named,
)
from apps.missions.services.plan import (
    HeldProgramme,
    PlanChange,
    approval_status,
    changing_plan,
    check_programme_dates,
    day_plans,
    hold_programme,
    trip_plan,
    visit_plan,
)
from apps.missions.services.volunteers import Moves, rebook, release_all
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.domain.text import normalize_label
from apps.platform.records import VersionGuard

NAME_TAKEN = "Another event already has that name."
DATE_FIELDS = {"starts_on": ScheduleField.STARTS_ON, "ends_on": ScheduleField.ENDS_ON}
_LABELS = frozenset({"title", "edition"})
_OWN_FIELDS = frozenset(
    {"title", "edition", "owner_id", "local_time", "time_zone", "venue", "actual_date", "outcome", *DATE_FIELDS}
)
# What is learned once the event is over.
AFTERWARDS = frozenset({"outcome", "actual_date", "actual_count"})


@dataclass(frozen=True, slots=True)
class NewEvent:
    """``parent_event_id`` names the mission trip it is part of."""

    type: EventType
    title: str
    parent_event_id: uuid.UUID | None = None
    edition: str = ""
    owner_id: uuid.UUID | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    local_time: time | None = None
    time_zone: str = "Africa/Nairobi"
    venue: str = ""


# --- Creating -------------------------------------------------------------------------------------


def register(
    caller: Caller, kind: ScopeType, name: str, *, parent_id: uuid.UUID | None = None, taken: str = NAME_TAKEN
) -> ScopeNode:
    """Register the scope of a new record and lock the caller's account with it, which refuses a caller whose access
    has changed. ``taken`` says what a name already in use means here."""
    try:
        return register_record_scope(
            kind, name, parent_id=parent_id, created_by=caller.user, actor=caller.user, now=caller.now
        )
    except ConflictError:
        raise AlreadyThereError(taken) from None


def check_new(new: NewEvent) -> None:
    rules.check_dates(new.starts_on, new.ends_on)
    rules.check_time_zone(new.time_zone)


def add_event(caller: Caller, node: ScopeNode, new: NewEvent, root: ProgrammeEvent | None = None) -> ProgrammeEvent:
    """Needs system rights. The caller holds the root, the scope and the people named."""
    return ProgrammeEvent.objects.create(
        id=node.pk,
        parent_event=root,
        type=new.type.value,
        title=normalize_label(new.title),
        edition=normalize_label(new.edition),
        owner_id=new.owner_id,
        starts_on=new.starts_on,
        ends_on=new.ends_on,
        local_time=new.local_time,
        time_zone=new.time_zone,
        venue=new.venue,
        created_by=caller.user,
        created_at=caller.now,
        updated_at=caller.now,
    )


def create_event(user: AppUser, new: NewEvent, *, now: datetime) -> ProgrammeEvent:
    """An event of its own, or another activity of a mission trip."""
    if new.type == EventType.MISSION_TRIP or new.type in rules.CHILD_TYPES:
        raise ValidationError("Mission trips, school visits and retreats are created on their own pages.")
    check_new(new)
    with acting(user, now) as caller:
        if new.parent_event_id is not None:
            part = begin_part(caller, new.parent_event_id, normalize_label(new.title), named(new.owner_id))
            with changing_plan(caller, part.root):
                event = add_event(caller, part.node, new, part.root)
                check_programme_dates(part.root)
            decision, node = part.decision, part.node
        else:
            decision = caller.authorize(Action.EVENT_EDIT)
            hold_people(named(new.owner_id))
            node = register(caller, ScopeType.EVENT, normalize_label(new.title))
            hold_members(caller, named(new.owner_id))
            with caller.elevated():
                event = add_event(caller, node, new)
        finish(caller, decision, "event.create", EVENT, event.pk, about_new(event, node))
        return event


def about_new(event: ProgrammeEvent, node: ScopeNode) -> dict[str, Any]:
    return {"type": event.type, **node.linked_access.as_metadata()}


def part_name(root: ProgrammeEvent, title: str) -> str:
    """Part of a mission trip is registered under the trip's code, because the names of all events are unique."""
    return f"{root.trip.occurrence_code} {title}"


@dataclass(frozen=True, slots=True)
class NewPart:
    """A mission trip held for a new part of it, whose scope is registered."""

    decision: PolicyDecision
    root: ProgrammeEvent
    node: ScopeNode


def find_mission(caller: Caller, mission_id: uuid.UUID) -> ProgrammeEvent:
    event = find_event(caller, mission_id)
    if event.type != EventType.MISSION_TRIP:
        raise NotFoundError("Mission trip not found.")
    return event


def begin_part(
    caller: Caller,
    mission_id: uuid.UUID,
    title: str,
    people: frozenset[uuid.UUID],
    *,
    also: Iterable[Action] = (),
    expected: VersionGuard | None = None,
    taken: str = NAME_TAKEN,
) -> NewPart:
    """``also`` names what the new part needs beyond the right to edit events."""
    seen = find_mission(caller, mission_id)
    decision = caller.authorize_each([Action.EVENT_EDIT, *also], event_target(seen), with_children=True)
    hold_people(people)
    with caller.elevated():
        name = part_name(ProgrammeEvent.objects.select_related("trip").get(pk=seen.pk), title)
    node = register(caller, ScopeType.EVENT, name, taken=taken)
    held = hold_programme(caller, seen, expected)
    held.require_movable()
    with caller.elevated():
        if held.root.children.filter(archived_at__isnull=True).count() >= rules.MAX_VISITS:
            raise ConflictError(f"A mission trip has at most {rules.MAX_VISITS} activities.")
    hold_members(caller, people)
    return NewPart(decision, held.root, node)


# --- Changing -------------------------------------------------------------------------------------


def _hold_with_name(
    caller: Caller, event: ProgrammeEvent, changes: Mapping[str, Any], people: frozenset[uuid.UUID]
) -> None:
    """The first locks of a change that may rename its event."""
    title = normalize_label(changes.get("title", event.title))
    if title == event.title:
        hold_caller(caller, joining=people)
        return
    hold_people(people)
    with caller.elevated():
        name = title
        if event.parent_event_id is not None:
            root = ProgrammeEvent.objects.select_related("trip").get(pk=event.parent_event_id)
            name = part_name(root, title)
        try:
            rename_record_scope(event.pk, name, actor=caller.user, now=caller.now)
        except ConflictError:
            raise AlreadyThereError(NAME_TAKEN) from None


def _apply_own(caller: Caller, event: ProgrammeEvent, changes: Mapping[str, Any], change: PlanChange) -> list[str]:
    """Set the fields every event has, and move its volunteers with it."""
    values = {name: value for name, value in changes.items() if name in _OWN_FIELDS}
    values.update({name: normalize_label(values[name]) for name in _LABELS & values.keys()})
    if "time_zone" in values:
        rules.check_time_zone(values["time_zone"])
    dates = DATE_FIELDS.keys() & values.keys()
    if dates and event.type == EventType.RETREAT:
        raise ValidationError("A retreat takes its dates from its days. Move the days instead.")
    before = {name: getattr(event, name) for name in dates}
    changed = event.apply(values)
    for name in dates:
        change.note(ScheduleSubject.EVENT, event.pk, DATE_FIELDS[name], before[name], values[name])
    old, new = before.get("starts_on"), event.starts_on
    if "starts_on" in changed and old is not None and new is not None:
        rebook(caller, Moves(events={event.pk: (new - old).days}))
    return ["owner" if name == "owner_id" else name for name in changed]


def _require_changeable(held: HeldProgramme, changes: Mapping[str, Any]) -> None:
    if held.event.phase == EventPhase.COMPLETED and AFTERWARDS.issuperset(changes):
        held.root.require_active()
        held.event.require_active()
    elif DATE_FIELDS.keys() & changes.keys():
        held.require_movable()
    else:
        held.require_open()


# Changes what only one type of event has, and returns the names of the fields that changed.
ChangeDetails = Callable[[Caller, ProgrammeEvent, Mapping[str, Any]], list[str]]
_PEOPLE = frozenset({"owner_id", "us_liaison_id", "kenya_coordinator_id", "contact_member_id"})
_COUNT_ACTIONS = {
    "planned_count": Action.MISSION_EDIT_PLANNED_COUNT,
    "actual_count": Action.MISSION_RECORD_ATTENDANCE,
}


def change_event(
    user: AppUser,
    event_id: uuid.UUID,
    changes: Mapping[str, Any],
    expected: VersionGuard,
    *,
    now: datetime,
    of_type: EventType | None = None,
    details: ChangeDetails | None = None,
) -> ProgrammeEvent:
    """``changes`` holds only the fields to change. Each needs its own authority: whoever counts the pupils who came
    need not be allowed to change how many were planned."""
    with acting(user, now) as caller:
        seen = find_event(caller, event_id)
        if of_type is not None and seen.type != of_type:
            raise NotFoundError("Event not found.")
        needed = [_COUNT_ACTIONS.get(name, Action.EVENT_EDIT) for name in changes]
        decision = caller.authorize_each(needed, event_target(seen))
        people = named(*(changes[name] for name in _PEOPLE & changes.keys()))
        _hold_with_name(caller, seen, changes, people)
        held = hold_programme(caller, seen, expected)
        event = held.event
        _require_changeable(held, changes)
        hold_members(caller, people)
        with changing_plan(caller, held.root) as change:
            changed = _apply_own(caller, event, changes, change)
            saved = list(changed)
            if details is not None:
                changed += details(caller, event, changes)
            if changed:
                event.save_revision(saved, now)
            check_programme_dates(held.root)
        finish(caller, decision, "event.update", EVENT, event.pk, {"fields": sorted(changed)})
        return event


# --- Phases ---------------------------------------------------------------------------------------


def _unmet(event: ProgrammeEvent) -> list[Gate]:
    """Needs system rights."""
    if event.type == EventType.MISSION_TRIP:
        return rules.trip_gates(trip_plan(event, approval_status(event)))
    if event.type == EventType.RETREAT:
        return rules.retreat_gates(day_plans(RetreatDay.objects.filter(retreat=event)))
    if event.type == EventType.SCHOOL_VISIT:
        return rules.visit_gates(visit_plan(event))
    return [] if event.starts_on is not None else [Gate.DATES_MISSING]


def _authorize_edit(caller: Caller, event: ProgrammeEvent) -> PolicyDecision:
    return caller.authorize(Action.EVENT_EDIT, event_target(event))


def _authorize_archiving(caller: Caller, event: ProgrammeEvent) -> PolicyDecision:
    """Archiving a mission also frees the volunteers of its parts."""
    reaches_parts = event.type == EventType.MISSION_TRIP
    return caller.authorize(Action.EVENT_EDIT, event_target(event), with_children=reaches_parts)


def _authorize_step(caller: Caller, event: ProgrammeEvent, command: PhaseCommand) -> PolicyDecision:
    if event.type == EventType.MISSION_TRIP and command in rules.ENDING_COMMANDS:
        reaches_parts = command == PhaseCommand.CANCEL
        return caller.authorize(Action.MISSION_END, event_target(event), with_children=reaches_parts)
    return _authorize_edit(caller, event)


def transition_event(
    user: AppUser, event_id: uuid.UUID, command: PhaseCommand, expected: VersionGuard, *, now: datetime
) -> ProgrammeEvent:
    """Move one event to its next phase. The parts of a mission trip keep their own phases: finishing the trip does
    not finish a visit that never took place. Calling an event off frees its volunteers."""
    with acting(user, now) as caller:
        seen = find_event(caller, event_id)
        decision = _authorize_step(caller, seen, command)
        hold_caller(caller)
        held = hold_programme(caller, seen, expected)
        event = held.event
        held.root.require_active()
        event.require_active()
        before = EventPhase(event.phase)
        after = rules.move_phase(before, command)
        if event is not held.root and rules.is_closed_to_parts(EventPhase(held.root.phase), command):
            raise PhaseChangeError("The mission trip this belongs to is completed or cancelled.")
        if command == PhaseCommand.COMPLETE:
            rules.check_over(EventType(event.type), event.ends_on, caller.today)
        released = 0
        with changing_plan(caller, held.root) as change:
            if command in rules.GATED_COMMANDS and (unmet := _unmet(event)):
                raise NotReadyError(unmet)
            event.phase = after.value
            event.save_revision(("phase",), now)
            change.note(ScheduleSubject.EVENT, event.pk, ScheduleField.PHASE, before.value, after.value)
            if command == PhaseCommand.CANCEL:
                released = release_all(caller, Q(event=event) | Q(event__parent_event=event))
            if command == PhaseCommand.REOPEN:
                check_programme_dates(held.root)
            if event is held.root and command in {PhaseCommand.CANCEL, PhaseCommand.REOPEN}:
                change.renew()
        finish(
            caller,
            decision,
            f"event.{command.lower()}",
            EVENT,
            event.pk,
            {"from_phase": before.value, "to_phase": after.value, "released": released},
        )
        return event


# --- Archiving ------------------------------------------------------------------------------------


def archive_event(
    user: AppUser, event_id: uuid.UUID, reason: str, expected: VersionGuard, *, now: datetime
) -> ProgrammeEvent:
    with acting(user, now) as caller:
        seen = find_event(caller, event_id)
        decision = _authorize_archiving(caller, seen)
        hold_caller(caller)
        held = hold_programme(caller, seen, expected)
        held.root.require_active()
        if held.event.type == EventType.RETREAT:
            raise ConflictError("A retreat stays with its mission trip. Cancel it instead.")
        if held.event.phase not in {*rules.CLOSED_PHASES, EventPhase.DRAFT}:
            raise ConflictError("Complete or cancel the event before archiving it.")
        with changing_plan(caller, held.root) as change:
            held.event.archive(user, reason, now)
            release_all(caller, Q(event=held.event) | Q(event__parent_event=held.event))
            if held.event is held.root:
                change.renew()
        finish(caller, decision, "event.archive", EVENT, held.event.pk, {"phase": held.event.phase})
        return held.event


def restore_event(user: AppUser, event_id: uuid.UUID, expected: VersionGuard, *, now: datetime) -> ProgrammeEvent:
    with acting(user, now) as caller:
        seen = find_event(caller, event_id)
        decision = _authorize_edit(caller, seen)
        hold_caller(caller)
        held = hold_programme(caller, seen, expected)
        if held.event is not held.root:
            held.root.require_active()
        with changing_plan(caller, held.root) as change:
            held.event.restore(now)
            check_programme_dates(held.root)
            if held.event is held.root:
                change.renew()
        finish(caller, decision, "event.restore", EVENT, held.event.pk, {"phase": held.event.phase})
        return held.event
