"""Mission allocations, for reading."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import QuerySet
from django.utils import timezone

from apps.finance.domain.allocations import AllocationStatus
from apps.finance.models import MissionAllocation
from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize
from apps.missions.selectors.events import get_mission
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.acting import coverage_for, event_scope
from apps.platform.services.paging import CursorPage, Keyset, cursor_page

ALLOCATIONS = Keyset("allocations", ("-created_at", "id"))


def _visible(user: AppUser, now: datetime) -> QuerySet[MissionAllocation]:
    coverage = coverage_for(user, Action.BUDGET_VIEW, now)
    allocations = MissionAllocation.objects.all()
    return allocations if coverage.everything else allocations.filter(mission_id__in=coverage.events)


def list_allocations(
    user: AppUser,
    event_id: uuid.UUID,
    *,
    cursor: str | None,
    limit: int,
    status: AllocationStatus | None = None,
    now: datetime | None = None,
) -> CursorPage[MissionAllocation]:
    now = now or timezone.now()
    get_mission(user, event_id, now)
    authorize(user, Action.BUDGET_VIEW, AuthorizationContext(now=now, required_scope=event_scope(event_id)))
    allocations = _visible(user, now).filter(mission_id=event_id)
    if status is not None:
        allocations = allocations.filter(status=status.value)
    return cursor_page(allocations, ALLOCATIONS, cursor=cursor, limit=limit)


def get_allocation(user: AppUser, allocation_id: uuid.UUID, now: datetime | None = None) -> MissionAllocation:
    allocation = _visible(user, now or timezone.now()).filter(pk=allocation_id).first()
    if allocation is None:
        raise NotFoundError()
    return allocation
