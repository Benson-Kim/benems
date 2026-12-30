"""A committee's budget: its treasurer drafts and sends it, and somebody else records the motion that adopted it."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from apps.finance.adapters import Gateways
from apps.finance.domain import budget_governance as governance
from apps.finance.domain import rules
from apps.finance.domain.budget_governance import BudgetHierarchyLevel, BudgetStatus
from apps.finance.domain.enums import BudgetCategory
from apps.finance.models import Budget, BudgetLine
from apps.finance.services.budget_context import (
    APPROVERS,
    BUDGET,
    as_treasurer,
    changing,
    found,
    lock_budgets,
    open_budgets,
    require_office,
    require_second_person,
    use_motion,
)
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.domain.money import Currency
from apps.platform.records import VersionGuard
from apps.workspaces.domain.offices import Office
from apps.workspaces.services.access import holds_office
from apps.workspaces.services.locks import Caller, hold_working, reading

WHAT = "Budget"


@dataclass(frozen=True, slots=True)
class BudgetTerms:
    """What a draft can still change about a budget as a whole."""

    title: str
    starts_on: date
    ends_on: date
    minor_virement_max_minor: int
    parent_id: uuid.UUID | None = None
    subject_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class PlannedLine:
    category: BudgetCategory
    description: str
    amount_minor: int
    is_admin_overhead: bool = False


def _check_terms(caller: Caller, terms: BudgetTerms, level: BudgetHierarchyLevel, currency: str) -> dict[str, object]:
    if terms.ends_on < terms.starts_on:
        raise ValidationError("The budget ends before it starts.")
    if not 0 <= terms.minor_virement_max_minor <= rules.MAX_MINOR:
        raise ValidationError("Enter a limit for small moves of zero or more.")
    governance.check_subject(level, terms.subject_id)
    if terms.subject_id is not None and not Gateways.budget_subjects[level].names([terms.subject_id]):
        raise ValidationError("Choose a cycle, event or school that exists.")
    if terms.parent_id is not None:
        parent = found(open_budgets(caller), terms.parent_id, "Parent budget")
        governance.check_parent(level, BudgetHierarchyLevel(parent.hierarchy_level))
        if parent.currency != currency:
            raise ValidationError("A budget belongs under one in the same currency.")
    return {
        "title": terms.title.strip(),
        "starts_on": terms.starts_on,
        "ends_on": terms.ends_on,
        "minor_virement_max_minor": terms.minor_virement_max_minor,
        "parent_id": terms.parent_id,
        "subject_id": terms.subject_id,
    }


def create_budget(
    user: AppUser,
    workspace_id: uuid.UUID,
    terms: BudgetTerms,
    *,
    level: BudgetHierarchyLevel,
    currency: Currency,
    now: datetime,
) -> Budget:
    with changing(user, now) as caller:
        workspace, decision = as_treasurer(caller, workspace_id)
        values = _check_terms(caller, terms, level, currency.value)
        hold_working(caller, workspace.pk)
        with caller.elevated():
            budget = Budget.objects.create(
                workspace=workspace,
                hierarchy_level=level.value,
                currency=currency.value,
                prepared_by=caller.user,
                created_at=now,
                updated_at=now,
                **values,
            )
        caller.finish(
            decision,
            "finance.budget.create",
            BUDGET,
            budget.pk,
            workspace,
            {"level": level.value, "currency": currency},
        )
        return budget


def _as_seen(user: AppUser, budget_id: uuid.UUID, now: datetime) -> Budget:
    with reading(user, now) as caller:
        return found(open_budgets(caller), budget_id, WHAT)


def update_budget(
    user: AppUser, budget_id: uuid.UUID, terms: BudgetTerms, *, expected: VersionGuard, now: datetime
) -> Budget:
    with changing(user, now) as caller:
        seen = found(open_budgets(caller), budget_id, WHAT)
        workspace, decision = as_treasurer(caller, seen.workspace_id)
        values = _check_terms(caller, terms, BudgetHierarchyLevel(seen.hierarchy_level), seen.currency)
        hold_working(caller, workspace.pk)
        with caller.elevated():
            budget = lock_budgets(budget_id)[budget_id]
            expected.check(budget.version)
            budget.require_draft()
            changed = budget.apply(values)
            budget.save_revision(changed, now)
        caller.finish(decision, "finance.budget.update", BUDGET, budget.pk, workspace, {"fields": sorted(changed)})
        return budget


def replace_lines(
    user: AppUser, budget_id: uuid.UUID, lines: Sequence[PlannedLine], *, expected: VersionGuard, now: datetime
) -> Budget:
    """A draft's lines as a whole, in the order given."""
    governance.check_line_count(lines)
    for line in lines:
        rules.check_amount(line.amount_minor)
    with changing(user, now) as caller:
        seen = found(open_budgets(caller), budget_id, WHAT)
        workspace, decision = as_treasurer(caller, seen.workspace_id)
        hold_working(caller, workspace.pk)
        with caller.elevated():
            budget = lock_budgets(budget_id)[budget_id]
            expected.check(budget.version)
            budget.require_draft()
            BudgetLine.objects.filter(budget=budget).delete()
            BudgetLine.objects.bulk_create(
                BudgetLine(
                    budget=budget,
                    position=position,
                    category=line.category.value,
                    description=line.description.strip(),
                    currency=budget.currency,
                    is_admin_overhead=line.is_admin_overhead,
                    original_approved_minor=line.amount_minor,
                    approved_minor=line.amount_minor,
                    created_at=now,
                    updated_at=now,
                )
                for position, line in enumerate(lines, start=1)
            )
            budget.save_revision((), now)
        caller.finish(
            decision,
            "finance.budget.set_lines",
            BUDGET,
            budget.pk,
            workspace,
            {"lines": len(lines), "total_minor": sum(line.amount_minor for line in lines)},
        )
        return budget


def submit_budget(user: AppUser, budget_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> Budget:
    with changing(user, now) as caller:
        seen = found(open_budgets(caller), budget_id, WHAT)
        workspace, decision = as_treasurer(caller, seen.workspace_id)
        hold_working(caller, workspace.pk)
        with caller.elevated():
            budget = lock_budgets(budget_id)[budget_id]
            expected.check(budget.version)
            if not budget.lines.exists():
                raise ConflictError("Add at least one line before sending the budget.")
            budget.submit(caller.user, now)
        caller.finish(decision, "finance.budget.submit", BUDGET, budget.pk, workspace)
        return budget


def return_budget(user: AppUser, budget_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> Budget:
    """Back to a draft: the treasurer takes it back, or whoever would ratify it asks for changes."""
    with changing(user, now) as caller:
        workspace = caller.own_workspace(found(open_budgets(caller), budget_id, WHAT).workspace_id)
        is_treasurer = holds_office(caller.seat(workspace), Office.TREASURER)
        action = Action.FINANCE_BUDGET_KEEP if is_treasurer else Action.FINANCE_BUDGET_APPROVE
        decision = require_office(caller, action, workspace, Office.TREASURER, *APPROVERS)
        hold_working(caller, workspace.pk)
        with caller.elevated():
            budget = lock_budgets(budget_id)[budget_id]
            expected.check(budget.version)
            budget.return_to_draft(now)
        caller.finish(decision, "finance.budget.return", BUDGET, budget.pk, workspace)
        return budget


def ratify_budget(
    user: AppUser, budget_id: uuid.UUID, motion_id: uuid.UUID, *, expected: VersionGuard, now: datetime
) -> Budget:
    seen = _as_seen(user, budget_id, now)
    with changing(user, now, people=(seen.prepared_by_id, seen.submitted_by_id)) as caller:
        workspace = caller.own_workspace(found(open_budgets(caller), budget_id, WHAT).workspace_id)
        decision = require_office(caller, Action.FINANCE_BUDGET_APPROVE, workspace, *APPROVERS)
        hold_working(caller, workspace.pk)
        with caller.elevated():
            motion = use_motion(workspace, motion_id)
            budget = lock_budgets(budget_id)[budget_id]
            expected.check(budget.version)
            governance.move_budget(BudgetStatus(budget.status), BudgetStatus.ACTIVE)
            require_second_person(caller, workspace, budget.prepared_by_id, budget.submitted_by_id)
            budget.ratify(caller.user, motion, now)
        caller.finish(decision, "finance.budget.ratify", BUDGET, budget.pk, workspace, {"motion_id": str(motion.pk)})
        return budget
