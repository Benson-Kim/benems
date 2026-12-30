from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from apps.finance.domain import rules
from apps.finance.domain.budget_governance import BudgetHierarchyLevel, BudgetStatus
from apps.finance.domain.enums import BudgetCategory
from apps.finance.domain.errors import CurrencyMismatchError, PoolRestrictionError
from apps.finance.models import BudgetLine, EventBudgetLine, FinancialRecord, FundPool, MissionAllocation
from apps.finance.services import journal
from apps.finance.services.context import LINE, Caller, amount_change, find, hold_event, lock, writing
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.domain.money import Currency
from apps.platform.records import VersionGuard

WHAT = "Budget line"


def _require_ceiling(caller: Caller, governance_line_id: uuid.UUID | None, event_id: uuid.UUID, currency: str) -> None:
    """Event staff cannot open a committee's budget, so this reads it with system rights."""
    if governance_line_id is None:
        return
    with caller.elevated():
        ceiling = BudgetLine.objects.filter(
            pk=governance_line_id,
            budget__status=BudgetStatus.ACTIVE.value,
            budget__hierarchy_level=BudgetHierarchyLevel.EVENT.value,
            budget__subject_id=event_id,
            budget__workspace__is_safeguarding_compartment=False,
        ).first()
    if ceiling is None:
        raise ValidationError("Choose a line of an active committee budget for this event.")
    if ceiling.currency != currency:
        raise CurrencyMismatchError("The committee's budget line is in another currency.")


def _require_pools_allow(caller: Caller, line: EventBudgetLine, category: BudgetCategory) -> None:
    """A donor's condition is about what was bought, so it also holds after the payment. Event staff never see which
    pool paid, so this reads with system rights and names none. The caller holds the line, so no payment joins it."""
    with caller.elevated():
        paid_by = FundPool.objects.filter(pk__in=line.allocations.values("movements__fund_pool"))
        allowed = [pool.restriction.allowed_categories for pool in paid_by]
    if any(categories and category not in categories for categories in allowed):
        raise PoolRestrictionError(
            "Payments under this line used money that is restricted to other categories. Keep its category, and add "
            "another line for other costs."
        )


def create_line(
    user: AppUser,
    event_id: uuid.UUID,
    *,
    category: BudgetCategory,
    description: str,
    currency: Currency,
    planned_minor: int,
    governance_line_id: uuid.UUID | None = None,
    now: datetime,
) -> EventBudgetLine:
    rules.check_amount(planned_minor)
    with writing(user, now) as caller:
        decision = caller.authorize(Action.BUDGET_EDIT, event_id=event_id)
        hold_event(event_id)
        _require_ceiling(caller, governance_line_id, event_id, currency.value)
        line = EventBudgetLine.objects.create(
            event_id=event_id,
            category=category.value,
            description=description.strip(),
            currency=currency.value,
            planned_minor=planned_minor,
            governance_line_id=governance_line_id,
            created_by=user,
            created_at=now,
            updated_at=now,
        )
        caller.finish(
            decision,
            "finance.budget_line.create",
            LINE,
            line.pk,
            {"event_id": str(event_id), "amount_minor": line.planned_minor, "currency": line.currency},
        )
        return line


def update_line(
    user: AppUser, line_id: uuid.UUID, changes: Mapping[str, Any], *, expected: VersionGuard, now: datetime
) -> EventBudgetLine:
    """``changes`` holds only the fields to change: category, description, the planned amount and the committee's
    ceiling. What was paid under the line follows it to another category in the ledger, but stays with the ceiling it
    counted against."""
    with writing(user, now) as caller:
        event_id = find(EventBudgetLine.objects.all(), line_id, WHAT).event_id
        decision = caller.authorize(Action.BUDGET_EDIT, event_id=event_id)
        hold_event(event_id)
        line = lock(EventBudgetLine, line_id, WHAT)
        expected.check(line.version)
        line.require_active()
        if "planned_minor" in changes:
            rules.check_amount(changes["planned_minor"])
        if changes.get("governance_line_id") != line.governance_line_id:
            _require_ceiling(caller, changes.get("governance_line_id"), event_id, line.currency)
        before, category = (line.currency, line.planned_minor), BudgetCategory(line.category)
        if (wanted := BudgetCategory(changes.get("category", category))) is not category:
            _require_pools_allow(caller, line, wanted)
        changed = line.apply(changes)
        if changed:
            line.save_revision(changed, now)
        if "category" in changed:
            journal.count_line(caller, line, category)
        caller.finish(
            decision,
            "finance.budget_line.update",
            LINE,
            line.pk,
            {
                "event_id": str(event_id),
                "fields": sorted(changed),
                **amount_change(before, (line.currency, line.planned_minor)),
            },
        )
        return line


def archive_line(
    user: AppUser, line_id: uuid.UUID, reason: str, *, expected: VersionGuard, now: datetime
) -> EventBudgetLine:
    with writing(user, now) as caller:
        event_id = find(EventBudgetLine.objects.all(), line_id, WHAT).event_id
        decision = caller.authorize(Action.BUDGET_EDIT, event_id=event_id)
        hold_event(event_id, to_change=False)
        line = lock(EventBudgetLine, line_id, WHAT)
        expected.check(line.version)
        if FinancialRecord.objects.filter(budget_line=line, archived_at__isnull=True).exists():
            raise ConflictError("Payments are charged to this line. Archive or move them first.")
        if MissionAllocation.objects.filter(budget_line=line, archived_at__isnull=True).exists():
            raise ConflictError("Allocations are charged to this line. Archive or move them first.")
        line.archive(user, reason, now)
        caller.finish(decision, "finance.budget_line.archive", LINE, line.pk, {"event_id": str(event_id)})
        return line


def restore_line(user: AppUser, line_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> EventBudgetLine:
    with writing(user, now) as caller:
        event_id = find(EventBudgetLine.objects.all(), line_id, WHAT).event_id
        decision = caller.authorize(Action.BUDGET_EDIT, event_id=event_id)
        hold_event(event_id)
        line = lock(EventBudgetLine, line_id, WHAT)
        expected.check(line.version)
        line.restore(now)
        caller.finish(decision, "finance.budget_line.restore", LINE, line.pk, {"event_id": str(event_id)})
        return line


def delete_line(user: AppUser, line_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> None:
    with writing(user, now) as caller:
        event_id = find(EventBudgetLine.objects.all(), line_id, WHAT).event_id
        decision = caller.authorize(Action.BUDGET_DELETE, event_id=event_id)
        hold_event(event_id, to_change=False)
        line = lock(EventBudgetLine, line_id, WHAT)
        expected.check(line.version)
        if line.archived_at is None:
            raise ConflictError("Archive this budget line before deleting it.")
        if (
            FinancialRecord.objects.filter(budget_line=line).exists()
            or MissionAllocation.objects.filter(budget_line=line).exists()
        ):
            raise ConflictError("Records are still charged to this line, some of them archived. Move them first.")
        line.delete()
        caller.finish(decision, "finance.budget_line.delete", LINE, line_id, {"event_id": str(event_id)})
