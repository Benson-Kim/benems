"""Budget lines of an event, for reading."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import QuerySet
from django.utils import timezone

from apps.finance.models import EventBudgetLine
from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize
from apps.missions.selectors.events import get_event
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.acting import coverage_for, event_scope
from apps.platform.services.paging import CursorPage, Keyset, cursor_page

LINES = Keyset("budget-lines", ("created_at", "id"))


def _visible(user: AppUser, now: datetime) -> QuerySet[EventBudgetLine]:
    coverage = coverage_for(user, Action.BUDGET_VIEW, now)
    lines = EventBudgetLine.objects.all()
    return lines if coverage.everything else lines.filter(event_id__in=coverage.events)


def list_lines(
    user: AppUser, event_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime | None = None
) -> CursorPage[EventBudgetLine]:
    now = now or timezone.now()
    get_event(user, event_id, now)
    authorize(user, Action.BUDGET_VIEW, AuthorizationContext(now=now, required_scope=event_scope(event_id)))
    return cursor_page(_visible(user, now).filter(event_id=event_id), LINES, cursor=cursor, limit=limit)


def get_line(user: AppUser, line_id: uuid.UUID, now: datetime | None = None) -> EventBudgetLine:
    line = _visible(user, now or timezone.now()).filter(pk=line_id).first()
    if line is None:
        raise NotFoundError()
    return line
