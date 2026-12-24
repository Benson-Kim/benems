"""Amounts are whole minor units (cents) with a currency code. A fraction or a string is refused."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, ClassVar, Literal

from pydantic import Field, StrictInt, StringConstraints

from apps.finance.domain.allocations import AllocationStatus, MovementKind
from apps.finance.domain.money import MAX_MINOR, Currency
from apps.finance.models import BudgetCategory, RecipientKind, SupportKind
from apps.identity.api.schemas import CursorQuery, Strict
from apps.platform.api.changes import Changes

AmountMinor = Annotated[StrictInt, Field(gt=0, le=MAX_MINOR)]
PoolName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
LineText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Purpose = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
FinanceReason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
Need = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
PeopleCount = Annotated[StrictInt, Field(gt=0, le=1_000_000)]


class FundPoolCreate(Strict):
    name: PoolName
    currency: Currency


class FundPoolUpdate(Strict):
    name: PoolName


class FundPoolAdjustment(Strict):
    kind: Literal[MovementKind.DEPOSIT, MovementKind.WITHDRAWAL]
    amount_minor: AmountMinor
    reason: FinanceReason


class FundPoolResponse(Strict):
    id: uuid.UUID
    version: int
    name: str
    currency: Currency
    pool_balance_minor: int
    reserved_minor: int
    spent_minor: int
    available_minor: int
    created_at: datetime
    updated_at: datetime


class FundPoolDetailResponse(FundPoolResponse):
    # False means the balances no longer add up to the pool's movements and someone must look into it.
    matches_ledger: bool


class FundPoolListResponse(Strict):
    items: list[FundPoolResponse]
    next_cursor: str | None


class FundMovementResponse(Strict):
    id: uuid.UUID
    kind: MovementKind
    amount_minor: int
    budget_line_id: uuid.UUID | None
    allocation_id: uuid.UUID | None
    reason: str
    actor_id: uuid.UUID
    created_at: datetime


class FundMovementListResponse(Strict):
    items: list[FundMovementResponse]
    next_cursor: str | None


class BudgetLineCreate(Strict):
    currency: Currency
    category: BudgetCategory
    description: LineText
    planned_minor: AmountMinor


class BudgetLineUpdate(Changes):
    category: BudgetCategory | None = None
    description: LineText | None = None
    planned_minor: AmountMinor | None = None


class BudgetLineFunding(Strict):
    """The pool that pays for the line, or null for none."""

    fund_pool_id: uuid.UUID | None


class BudgetLineResponse(Strict):
    id: uuid.UUID
    version: int
    event_id: uuid.UUID
    currency: Currency
    fund_pool_id: uuid.UUID | None
    category: BudgetCategory
    description: str
    planned_minor: int
    reserved_minor: int
    spent_minor: int
    created_at: datetime
    updated_at: datetime


class BudgetLineListResponse(Strict):
    items: list[BudgetLineResponse]
    next_cursor: str | None


class AllocationQuery(CursorQuery):
    status: AllocationStatus | None = None


class AllocationCreate(Strict):
    """The currency is the budget line's. Who contributed is recorded by the server and cannot be sent."""

    budget_line_id: uuid.UUID
    amount_minor: AmountMinor
    purpose: Purpose
    support_kind: SupportKind
    recipient_kind: RecipientKind
    beneficiary_id: uuid.UUID | None = None
    school_id: uuid.UUID | None = None
    need: Need = ""
    people_count: PeopleCount | None = None


class AllocationUpdate(Changes):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"beneficiary_id", "school_id", "people_count"})

    budget_line_id: uuid.UUID | None = None
    amount_minor: AmountMinor | None = None
    purpose: Purpose | None = None
    support_kind: SupportKind | None = None
    recipient_kind: RecipientKind | None = None
    beneficiary_id: uuid.UUID | None = None
    school_id: uuid.UUID | None = None
    need: Need | None = None
    people_count: PeopleCount | None = None


class AllocationClose(Strict):
    reason: FinanceReason


class AllocationResponse(Strict):
    id: uuid.UUID
    version: int
    event_id: uuid.UUID
    budget_line_id: uuid.UUID
    currency: Currency
    amount_minor: int
    purpose: str
    support_kind: SupportKind
    recipient_kind: RecipientKind
    beneficiary_id: uuid.UUID | None
    school_id: uuid.UUID | None
    need: str
    people_count: int | None
    status: AllocationStatus
    contributor_user_ids: list[uuid.UUID]
    approved_by_id: uuid.UUID | None
    approved_at: datetime | None
    closed_reason: str
    created_at: datetime
    updated_at: datetime


class AllocationListResponse(Strict):
    items: list[AllocationResponse]
    next_cursor: str | None
