"""Retreat days, sessions and facilitators a person may read."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.identity.domain.policy import Action
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.missions.domain.programme import MAX_SESSIONS_PER_DAY, AssignmentStatus
from apps.missions.models import FacilitatorAssignment, RetreatDay, RetreatSession
from apps.missions.selectors.events import get_event
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.acting import coverage_for


def visible_sessions(user: AppUser, now: datetime) -> QuerySet[RetreatSession]:
    coverage = coverage_for(user, Action.EVENT_VIEW, now)
    if coverage.everything:
        return RetreatSession.objects.all()
    return RetreatSession.objects.filter(
        Q(pk__in=coverage.ids(ScopeType.RETREAT_SESSION)) | Q(event_id__in=coverage.extended_events)
    )


def visible_days(user: AppUser, now: datetime) -> QuerySet[RetreatDay]:
    coverage = coverage_for(user, Action.EVENT_VIEW, now)
    if coverage.everything:
        return RetreatDay.objects.all()
    return RetreatDay.objects.filter(
        Q(pk__in=coverage.ids(ScopeType.RETREAT_DAY))
        | Q(event_id__in=coverage.extended_events)
        | Q(pk__in=visible_sessions(user, now).values("day_id"))
    )


def list_days(user: AppUser, event_id: uuid.UUID, now: datetime | None = None) -> list[RetreatDay]:
    now = now or timezone.now()
    get_event(user, event_id, now)
    return list(visible_days(user, now).filter(event_id=event_id).order_by("day_number"))


def get_day(user: AppUser, day_id: uuid.UUID, now: datetime | None = None) -> RetreatDay:
    day = visible_days(user, now or timezone.now()).filter(pk=day_id).first()
    if day is None:
        raise NotFoundError()
    return day


def list_sessions(user: AppUser, day_id: uuid.UUID, now: datetime | None = None) -> list[RetreatSession]:
    now = now or timezone.now()
    get_day(user, day_id, now)
    sessions = visible_sessions(user, now).filter(day_id=day_id)
    return list(sessions.order_by("starts_at", "created_at", "id")[:MAX_SESSIONS_PER_DAY])


def get_session(user: AppUser, session_id: uuid.UUID, now: datetime | None = None) -> RetreatSession:
    session = visible_sessions(user, now or timezone.now()).filter(pk=session_id).first()
    if session is None:
        raise NotFoundError()
    return session


def list_facilitators(user: AppUser, session_id: uuid.UUID, now: datetime | None = None) -> list[FacilitatorAssignment]:
    session = get_session(user, session_id, now)
    return list(session.assignments.filter(status=AssignmentStatus.ACTIVE.value).order_by("created_at", "id"))


def get_assignment(user: AppUser, assignment_id: uuid.UUID, now: datetime | None = None) -> FacilitatorAssignment:
    sessions = visible_sessions(user, now or timezone.now())
    found = (
        FacilitatorAssignment.objects.filter(pk=assignment_id, session__in=sessions).select_related("session").first()
    )
    if found is None:
        raise NotFoundError()
    return found
