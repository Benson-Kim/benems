"""Budget lines of an event. A line plans spending; organization-wide staff decide which pool funds it."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.utils import timezone

from apps.finance.domain.money import Currency
from apps.finance.models import BudgetCategory, EventBudgetLine
from apps.finance.selectors.budgets import get_line
from apps.finance.services.locks import Held, lock_finance
from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize
from apps.missions.domain.programme import EventPhase
from apps.missions.models import ProgrammeEvent
from apps.missions.selectors.events import get_event
from apps.missions.services.access import lock_event
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.platform.records import apply_changes
from apps.platform.services.acting import event_scope, hold_accounts, record_success


@dataclass(frozen=True, slots=True)
class LineDraft:
    currency: Currency
    category: BudgetCategory
    description: str
    planned_minor: int


def assert_open(event: ProgrammeEvent) -> None:
    """A finished event can still settle its costs; an archived or cancelled one takes no new spending."""
    event.require_active()
    if event.phase == EventPhase.CANCELLED.value:
        raise ConflictError("This event is cancelled.")


def create_line(user: AppUser, event_id: uuid.UUID, draft: LineDraft, now: datetime | None = None) -> EventBudgetLine:
    now = now or timezone.now()
    get_event(user, event_id, now)
    decision = authorize(user, Action.BUDGET_EDIT, AuthorizationContext(now=now, required_scope=event_scope(event_id)))
    hold_accounts(user)
    assert_open(lock_event(user, event_id))
    line = EventBudgetLine.objects.create(
        event_id=event_id,
        currency=draft.currency.value,
        category=draft.category.value,
        description=draft.description,
        planned_minor=draft.planned_minor,
        created_at=now,
        updated_at=now,
    )
    record_success(user, decision, "finance.line.create", "budget_line", line.pk, {"event_id": str(event_id)})
    return line


def _held(user: AppUser, line_id: uuid.UUID, if_match: IfMatch, pools: list[uuid.UUID]) -> tuple[Held, EventBudgetLine]:
    held = lock_finance(user, pools=pools, lines=[line_id])
    line = held.lines[line_id]
    if_match.check(line.version)
    assert_open(held.events[line.event_id])
    return held, line


def update_line(
    user: AppUser, line_id: uuid.UUID, changes: Mapping[str, Any], if_match: IfMatch, now: datetime | None = None
) -> EventBudgetLine:
    """Edit a line. Raising the plan of a funded line commits more of the pool, so it needs pool authority."""
    now = now or timezone.now()
    found = get_line(user, line_id, now)
    decision = authorize(
        user, Action.BUDGET_EDIT, AuthorizationContext(now=now, required_scope=event_scope(found.event_id))
    )
    _, line = _held(user, line_id, if_match, [])
    planned = changes.get("planned_minor", line.planned_minor)
    if planned > line.planned_minor and line.fund_pool_id is not None:
        authorize(user, Action.FUND_POOL_MANAGE, AuthorizationContext(now=now))
    if planned < line.reserved_minor + line.spent_minor:
        raise ConflictError("The plan cannot go below what is already reserved and spent.")
    line.save_revision(apply_changes(line, changes, ("category", "description", "planned_minor")), now)
    record_success(user, decision, "finance.line.update", "budget_line", line.pk, {"planned_minor": planned})
    return line


def fund_line(
    user: AppUser, line_id: uuid.UUID, pool_id: uuid.UUID | None, if_match: IfMatch, now: datetime | None = None
) -> EventBudgetLine:
    """Choose the pool that pays for a line, or none. Fixed while any of its money is reserved or spent."""
    now = now or timezone.now()
    get_line(user, line_id, now)
    decision = authorize(user, Action.FUND_POOL_MANAGE, AuthorizationContext(now=now))
    held, line = _held(user, line_id, if_match, [pool_id] if pool_id else [])
    if line.reserved_minor + line.spent_minor and pool_id != line.fund_pool_id:
        raise ConflictError("Money from this line is already committed, so its fund pool cannot change.")
    if pool_id is not None and held.pools[pool_id].currency != line.currency:
        raise ValidationError("Choose a fund pool in the line's currency.")
    line.fund_pool_id = pool_id
    line.save_revision(["fund_pool"], now)
    record_success(
        user, decision, "finance.line.fund", "budget_line", line.pk, {"fund_pool_id": str(pool_id) if pool_id else ""}
    )
    return line
