"""Finance records as the API describes them."""

from __future__ import annotations

from apps.finance.api import schemas as s
from apps.finance.domain.allocations import AllocationStatus, MovementKind
from apps.finance.domain.money import Currency
from apps.finance.models import (
    BudgetCategory,
    EventBudgetLine,
    FundMovement,
    FundPool,
    MissionAllocation,
    RecipientKind,
    SupportKind,
)


def pool_response(pool: FundPool) -> s.FundPoolResponse:
    return s.FundPoolResponse(
        id=pool.pk,
        version=pool.version,
        name=pool.name,
        currency=Currency(pool.currency),
        pool_balance_minor=pool.pool_balance_minor,
        reserved_minor=pool.reserved_minor,
        spent_minor=pool.spent_minor,
        available_minor=pool.available_minor,
        created_at=pool.created_at,
        updated_at=pool.updated_at,
    )


def movement_response(movement: FundMovement) -> s.FundMovementResponse:
    return s.FundMovementResponse(
        id=movement.pk,
        kind=MovementKind(movement.kind),
        amount_minor=movement.amount_minor,
        budget_line_id=movement.budget_line_id,
        allocation_id=movement.allocation_id,
        reason=movement.reason,
        actor_id=movement.actor_id,
        created_at=movement.created_at,
    )


def line_response(line: EventBudgetLine) -> s.BudgetLineResponse:
    return s.BudgetLineResponse(
        id=line.pk,
        version=line.version,
        event_id=line.event_id,
        currency=Currency(line.currency),
        fund_pool_id=line.fund_pool_id,
        category=BudgetCategory(line.category),
        description=line.description,
        planned_minor=line.planned_minor,
        reserved_minor=line.reserved_minor,
        spent_minor=line.spent_minor,
        created_at=line.created_at,
        updated_at=line.updated_at,
    )


def allocation_response(allocation: MissionAllocation) -> s.AllocationResponse:
    return s.AllocationResponse(
        id=allocation.pk,
        version=allocation.version,
        event_id=allocation.mission_id,
        budget_line_id=allocation.budget_line_id,
        currency=Currency(allocation.currency),
        amount_minor=allocation.amount_minor,
        purpose=allocation.purpose,
        support_kind=SupportKind(allocation.support_kind),
        recipient_kind=RecipientKind(allocation.recipient_kind),
        beneficiary_id=allocation.beneficiary_id,
        school_id=allocation.school_id,
        need=allocation.need,
        people_count=allocation.people_count,
        status=AllocationStatus(allocation.status),
        contributor_user_ids=list(allocation.contributor_user_ids),
        approved_by_id=allocation.approved_by_id,
        approved_at=allocation.approved_at,
        closed_reason=allocation.closed_reason,
        created_at=allocation.created_at,
        updated_at=allocation.updated_at,
    )
