"""Events and mission trips. Creating an event registers the scope that grants on it point at, in the same
transaction and with the same id."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize
from apps.identity.services.scopes import register_record_scope, rename_record_scope
from apps.missions.domain.programme import EventPhase, EventType, assert_phase_change
from apps.missions.models import FacilitatorAssignment, MissionTrip, ProgrammeEvent
from apps.missions.selectors.events import get_event, get_mission
from apps.missions.services.access import authorize_event, lock_event, release_assignments
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.platform.records import apply_changes, is_duplicate
from apps.platform.services.acting import hold_accounts, record_success
from apps.teams.selectors.members import current_members

MAX_SCOPE_NAME = 128
EDITABLE = ("title", "edition", "phase", "local_date", "local_time", "timezone", "venue", "owner_id")
TRIP_EDITABLE = ("cycle_label", "planned_arrival", "planned_departure", "us_liaison_id", "kenya_coordinator_id")


@dataclass(frozen=True, slots=True)
class EventDraft:
    type: EventType
    title: str
    edition: str = ""
    owner_id: uuid.UUID | None = None
    local_date: date | None = None
    local_time: time | None = None
    timezone: str = ""
    venue: str = ""


@dataclass(frozen=True, slots=True)
class TripDraft:
    occurrence_code: str
    cycle_label: str = ""
    planned_arrival: date | None = None
    planned_departure: date | None = None
    us_liaison_id: uuid.UUID | None = None
    kenya_coordinator_id: uuid.UUID | None = None


def scope_name(title: str, edition: str) -> str:
    """The name people pick when giving access to the event; the edition tells two years of it apart."""
    name = f"{title} ({edition})" if edition else title
    if len(name) > MAX_SCOPE_NAME:
        raise ValidationError(f"The title and edition together can have at most {MAX_SCOPE_NAME - 3} characters.")
    return name


def _assert_current(ids: set[uuid.UUID | None], now: datetime) -> None:
    current_members({member_id for member_id in ids if member_id is not None}, now)


def _assert_time_has_zone(local_time: time | None, zone: str) -> None:
    if local_time is not None and not zone:
        raise ValidationError("Give the time zone of the local time.")


def _create(user: AppUser, draft: EventDraft, now: datetime) -> tuple[ProgrammeEvent, dict[str, object]]:
    _assert_current({draft.owner_id}, now)
    _assert_time_has_zone(draft.local_time, draft.timezone)
    scope = register_record_scope(ScopeType.EVENT, scope_name(draft.title, draft.edition), created_by=user, now=now)
    event = ProgrammeEvent.objects.create(
        id=scope.pk,
        type=draft.type.value,
        title=draft.title,
        edition=draft.edition,
        owner_id=draft.owner_id,
        local_date=draft.local_date,
        local_time=draft.local_time,
        timezone=draft.timezone,
        venue=draft.venue,
        created_by=user,
        created_at=now,
        updated_at=now,
    )
    return event, scope.linked_access.as_metadata()


def create_event(user: AppUser, draft: EventDraft, now: datetime | None = None) -> ProgrammeEvent:
    now = now or timezone.now()
    decision = authorize(user, Action.EVENT_EDIT, AuthorizationContext(now=now))
    if draft.type == EventType.MISSION_TRIP:
        raise ValidationError("Create a mission trip as a mission.")
    event, linked = _create(user, draft, now)
    record_success(user, decision, "event.create", "event", event.pk, {"type": event.type, **linked})
    return event


def update_event(
    user: AppUser, event_id: uuid.UUID, changes: Mapping[str, Any], if_match: IfMatch, now: datetime | None = None
) -> ProgrammeEvent:
    """Edit an event. Cancelling it frees its facilitators. Names are unique across every event, so renaming
    takes the same authority as creating one: a refusal would tell anyone else that another event exists."""
    now = now or timezone.now()
    found = get_event(user, event_id, now)
    decision = authorize_event(user, Action.EVENT_EDIT, event_id, now)
    title, edition = changes.get("title", found.title), changes.get("edition", found.edition)
    linked: dict[str, object] = {}
    if (title, edition) != (found.title, found.edition):
        authorize(user, Action.EVENT_EDIT, AuthorizationContext(now=now))
        if_match.check(found.version)
        found.require_active()
        linked = rename_record_scope(event_id, scope_name(title, edition), now=now).linked_access.as_metadata()
    else:
        hold_accounts(user)
    # The version is checked again under the lock, so the names compared above are still the event's own.
    event = lock_event(user, event_id)
    if_match.check(event.version)
    event.require_active()
    before = EventPhase(event.phase)
    if changes.get("owner_id") not in {None, event.owner_id}:
        _assert_current({changes["owner_id"]}, now)
    changed = apply_changes(event, changes, EDITABLE)
    _assert_time_has_zone(event.local_time, event.timezone)
    after = EventPhase(event.phase)
    assert_phase_change(before, after)
    released = 0
    if after == EventPhase.CANCELLED and before != after:
        released = _release_all(user, event, now)
    event.save_revision(changed, now)
    record_success(
        user, decision, "event.update", "event", event.pk, {"phase": after.value, "released": released, **linked}
    )
    return event


def _editable(
    user: AppUser, event_id: uuid.UUID, if_match: IfMatch, now: datetime
) -> tuple[ProgrammeEvent, PolicyDecision]:
    get_event(user, event_id, now)
    decision = authorize_event(user, Action.EVENT_EDIT, event_id, now)
    hold_accounts(user)
    event = lock_event(user, event_id)
    if_match.check(event.version)
    return event, decision


def _release_all(user: AppUser, event: ProgrammeEvent, now: datetime) -> int:
    return release_assignments(user, FacilitatorAssignment.objects.filter(event=event), now)


def archive_event(
    user: AppUser, event_id: uuid.UUID, reason: str, if_match: IfMatch, now: datetime | None = None
) -> ProgrammeEvent:
    now = now or timezone.now()
    event, decision = _editable(user, event_id, if_match, now)
    event.require_active()
    released = _release_all(user, event, now)
    event.archive(user, reason, now)
    record_success(user, decision, "event.archive", "event", event.pk, {"released": released})
    return event


def restore_event(user: AppUser, event_id: uuid.UUID, if_match: IfMatch, now: datetime | None = None) -> ProgrammeEvent:
    """Bring an archived event back. Facilitators released when it was archived are assigned again by hand."""
    now = now or timezone.now()
    event, decision = _editable(user, event_id, if_match, now)
    event.restore(now)
    record_success(user, decision, "event.restore", "event", event.pk)
    return event


def _assert_dates(arrival: date | None, departure: date | None) -> None:
    if arrival and departure and departure < arrival:
        raise ValidationError("The departure cannot be before the arrival.")


def create_mission(user: AppUser, event: EventDraft, trip: TripDraft, now: datetime | None = None) -> MissionTrip:
    now = now or timezone.now()
    decision = authorize(user, Action.EVENT_EDIT, AuthorizationContext(now=now))
    if event.type != EventType.MISSION_TRIP:
        raise ValidationError("A mission is an event of the mission trip type.")
    _assert_dates(trip.planned_arrival, trip.planned_departure)
    _assert_current({trip.us_liaison_id, trip.kenya_coordinator_id}, now)
    created, linked = _create(user, event, now)
    try:
        with transaction.atomic():
            mission = MissionTrip.objects.create(
                event=created,
                occurrence_code=trip.occurrence_code,
                cycle_label=trip.cycle_label,
                planned_arrival=trip.planned_arrival,
                planned_departure=trip.planned_departure,
                us_liaison_id=trip.us_liaison_id,
                kenya_coordinator_id=trip.kenya_coordinator_id,
                created_at=now,
                updated_at=now,
            )
    except IntegrityError as error:
        if not is_duplicate(error):
            raise
        raise ConflictError("Another mission already uses that code.") from None
    record_success(user, decision, "mission.create", "mission", mission.pk, linked)
    return mission


def update_mission(
    user: AppUser, event_id: uuid.UUID, changes: Mapping[str, Any], if_match: IfMatch, now: datetime | None = None
) -> MissionTrip:
    """Edit the trip's own details. New dates start a new programme revision."""
    now = now or timezone.now()
    get_mission(user, event_id, now)
    decision = authorize_event(user, Action.EVENT_EDIT, event_id, now)
    hold_accounts(user)
    lock_event(user, event_id).require_active()
    mission = MissionTrip.objects.select_for_update(no_key=True, of=("self",)).select_related("event").get(pk=event_id)
    if_match.check(mission.version)
    dates = (mission.planned_arrival, mission.planned_departure)
    people = {
        changes[name]
        for name in ("us_liaison_id", "kenya_coordinator_id")
        if name in changes and changes[name] != getattr(mission, name)
    }
    _assert_current(people, now)
    changed = apply_changes(mission, changes, TRIP_EDITABLE)
    _assert_dates(mission.planned_arrival, mission.planned_departure)
    if (mission.planned_arrival, mission.planned_departure) != dates:
        mission.programme_revision += 1
        changed.append("programme_revision")
    mission.save_revision(changed, now)
    record_success(
        user, decision, "mission.update", "mission", mission.pk, {"programme_revision": mission.programme_revision}
    )
    return mission
