"""Events and mission trips a person may read."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import QuerySet
from django.utils import timezone

from apps.identity.domain.policy import Action
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.missions.domain.programme import EventPhase, EventType
from apps.missions.models import MissionTrip, ProgrammeEvent
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.acting import coverage_for, elevated
from apps.platform.services.paging import CursorPage, Keyset, cursor_page

EVENTS = Keyset("events", ("-created_at", "id"))
MISSIONS = Keyset("missions", ("-created_at", "event_id"))


def visible_events(user: AppUser, now: datetime) -> QuerySet[ProgrammeEvent]:
    coverage = coverage_for(user, Action.EVENT_VIEW, now)
    if coverage.everything:
        return ProgrammeEvent.objects.all()
    retreats = coverage.ids(ScopeType.RETREAT_DAY) | coverage.ids(ScopeType.RETREAT_SESSION)
    with elevated(user):
        parents = set(ScopeNode.objects.filter(pk__in=retreats).values_list("parent_id", flat=True))
    return ProgrammeEvent.objects.filter(pk__in=coverage.events | parents)


def list_events(
    user: AppUser,
    *,
    cursor: str | None,
    limit: int,
    type: EventType | None = None,
    phase: EventPhase | None = None,
    archived: bool = False,
    now: datetime | None = None,
) -> CursorPage[ProgrammeEvent]:
    events = visible_events(user, now or timezone.now()).filter(archived_at__isnull=not archived)
    if type is not None:
        events = events.filter(type=type.value)
    if phase is not None:
        events = events.filter(phase=phase.value)
    return cursor_page(events, EVENTS, cursor=cursor, limit=limit)


def get_event(user: AppUser, event_id: uuid.UUID, now: datetime | None = None) -> ProgrammeEvent:
    event = visible_events(user, now or timezone.now()).filter(pk=event_id).first()
    if event is None:
        raise NotFoundError()
    return event


def list_missions(
    user: AppUser, *, cursor: str | None, limit: int, now: datetime | None = None
) -> CursorPage[MissionTrip]:
    events = visible_events(user, now or timezone.now()).filter(archived_at__isnull=True)
    trips = MissionTrip.objects.filter(event__in=events).select_related("event")
    return cursor_page(trips, MISSIONS, cursor=cursor, limit=limit)


def get_mission(user: AppUser, event_id: uuid.UUID, now: datetime | None = None) -> MissionTrip:
    events = visible_events(user, now or timezone.now())
    trip = MissionTrip.objects.filter(event__in=events, pk=event_id).select_related("event").first()
    if trip is None:
        raise NotFoundError()
    return trip
