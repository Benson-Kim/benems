"""What a caller may find. The database decides the same thing again for itself; a test compares the two."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db.models import Model, Q, QuerySet

from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import ScopeType
from apps.missions.models import (
    EventParticipation,
    LogisticsItem,
    OperationsPackTicket,
    PlanApproval,
    ProgrammeEvent,
    RetreatDay,
    RetreatDayAttendance,
    RetreatSession,
    ScheduleChange,
    SchoolCohortDayCount,
    VolunteerAssignment,
)
from apps.missions.services.context import Caller
from apps.platform.domain.errors import NotFoundError


@dataclass(frozen=True, slots=True)
class Reach:
    """The scopes the caller's live grants open."""

    organization: bool
    events: frozenset[uuid.UUID]
    events_with_children: frozenset[uuid.UUID]
    days: frozenset[uuid.UUID]
    sessions: frozenset[uuid.UUID]


def reach_of(caller: Caller) -> Reach:
    grants = [
        grant
        for grant in caller.actor.grants
        if grant.is_live(caller.now) and grant.role in RULES[Action.EVENT_VIEW].roles
    ]

    def ids(kind: ScopeType, *, extended: bool = False) -> frozenset[uuid.UUID]:
        return frozenset(
            grant.scope.scope_id
            for grant in grants
            if grant.scope.kind == kind
            and grant.scope.scope_id is not None
            and (grant.include_descendants or not extended)
        )

    return Reach(
        organization=any(grant.scope.kind == ScopeType.ORGANIZATION for grant in grants),
        events=ids(ScopeType.EVENT),
        events_with_children=ids(ScopeType.EVENT, extended=True),
        days=ids(ScopeType.RETREAT_DAY),
        sessions=ids(ScopeType.RETREAT_SESSION),
    )


# Access to a record's parent is asked for in a subquery, never through a join: the database hides the retreat and the
# trip from someone who was given one day, and a join to a hidden row would take the day itself away.


def _events(reach: Reach) -> QuerySet[ProgrammeEvent]:
    if reach.organization:
        return ProgrammeEvent.objects.all()
    return ProgrammeEvent.objects.filter(Q(pk__in=reach.events) | Q(parent_event_id__in=reach.events_with_children))


def _days(reach: Reach) -> QuerySet[RetreatDay]:
    if reach.organization:
        return RetreatDay.objects.all()
    covered = Q(pk__in=reach.events_with_children) | Q(parent_event_id__in=reach.events_with_children)
    return RetreatDay.objects.filter(
        Q(pk__in=reach.days) | Q(retreat_id__in=ProgrammeEvent.objects.filter(covered).values("pk"))
    )


def _sessions(reach: Reach) -> QuerySet[RetreatSession]:
    if reach.organization:
        return RetreatSession.objects.all()
    return RetreatSession.objects.filter(Q(pk__in=reach.sessions) | Q(day_id__in=_days(reach).values("pk")))


def visible_events(caller: Caller) -> QuerySet[ProgrammeEvent]:
    return _events(reach_of(caller))


def visible_days(caller: Caller) -> QuerySet[RetreatDay]:
    return _days(reach_of(caller))


def visible_sessions(caller: Caller) -> QuerySet[RetreatSession]:
    return _sessions(reach_of(caller))


def _of_events[M: Model](caller: Caller, model: type[M]) -> QuerySet[M]:
    reach = reach_of(caller)
    records = model._default_manager.all()
    return records if reach.organization else records.filter(event_id__in=_events(reach).values("pk"))


def _of_days[M: Model](caller: Caller, model: type[M]) -> QuerySet[M]:
    reach = reach_of(caller)
    records = model._default_manager.all()
    return records if reach.organization else records.filter(day_id__in=_days(reach).values("pk"))


def visible_participations(caller: Caller) -> QuerySet[EventParticipation]:
    return _of_events(caller, EventParticipation)


def visible_logistics(caller: Caller) -> QuerySet[LogisticsItem]:
    return _of_events(caller, LogisticsItem)


def visible_approvals(caller: Caller) -> QuerySet[PlanApproval]:
    return _of_events(caller, PlanApproval)


def visible_day_attendance(caller: Caller) -> QuerySet[RetreatDayAttendance]:
    return _of_days(caller, RetreatDayAttendance)


def visible_school_counts(caller: Caller) -> QuerySet[SchoolCohortDayCount]:
    return _of_days(caller, SchoolCohortDayCount)


def visible_assignments(caller: Caller) -> QuerySet[VolunteerAssignment]:
    reach = reach_of(caller)
    if reach.organization:
        return VolunteerAssignment.objects.all()
    return VolunteerAssignment.objects.filter(
        Q(day__isnull=True, event_id__in=_events(reach).values("pk"))
        | Q(day_id__in=_days(reach).values("pk"))
        | Q(session_id__in=_sessions(reach).values("pk"))
    )


def visible_schedule_changes(caller: Caller) -> QuerySet[ScheduleChange]:
    """A line about a visit, a day or a session is part of that activity, so the mission alone does not open it."""
    changes = _of_events(caller, ScheduleChange)
    if reach_of(caller).organization:
        return changes
    return changes.filter(
        Q(subject_id__in=visible_events(caller).values("pk"))
        | Q(subject_id__in=visible_days(caller).values("pk"))
        | Q(subject_id__in=visible_sessions(caller).values("pk"))
    )


def own_packs(caller: Caller) -> QuerySet[OperationsPackTicket]:
    return _of_events(caller, OperationsPackTicket).filter(requested_by_id=caller.user.pk)


def covers_children(caller: Caller, event: ProgrammeEvent) -> bool:
    reach = reach_of(caller)
    return reach.organization or bool({event.pk, event.parent_event_id} & reach.events_with_children)


def find_event(caller: Caller, event_id: uuid.UUID) -> ProgrammeEvent:
    event = visible_events(caller).filter(pk=event_id).first()
    if event is None:
        raise NotFoundError("Event not found.")
    return event


def find_day(caller: Caller, day_id: uuid.UUID) -> RetreatDay:
    day = visible_days(caller).filter(pk=day_id).first()
    if day is None:
        raise NotFoundError("Retreat day not found.")
    return day


def find_session(caller: Caller, session_id: uuid.UUID) -> RetreatSession:
    session = visible_sessions(caller).filter(pk=session_id).first()
    if session is None:
        raise NotFoundError("Retreat session not found.")
    return session
