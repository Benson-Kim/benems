"""Contract for committee budgets, the money promised under them and the changes to their ceilings."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from pydantic import Field

from apps.finance.api.schemas import AmountMinor, PersonRef, PoolRestriction, Reason, ShortText, UtcDatetime
from apps.finance.domain import rules
from apps.finance.domain.budget_governance import (
    MAX_BUDGET_LINES,
    MAX_TITLE,
    BudgetHierarchyLevel,
    BudgetStatus,
    EncumbranceEventKind,
    EncumbranceSourceType,
    OverrideStatus,
    VirementStatus,
    VirementTier,
)
from apps.finance.domain.enums import BudgetCategory
from apps.identity.api.endpoints import CursorResponse, Search, text
from apps.identity.api.schemas import CursorQuery, Strict
from apps.platform.domain.money import Currency
from apps.workspaces.domain.offices import Office

Title = Annotated[str, text(MAX_TITLE, required=True)]
MinorLimit = Annotated[int, Field(ge=0, le=rules.MAX_MINOR, strict=True)]


# --- Budgets --------------------------------------------------------------------------------------


class BudgetTermsInput(Strict):
    title: Title
    starts_on: date
    ends_on: date
    minor_virement_max_minor: MinorLimit = Field(
        description="The largest move between two lines that the treasurer and the chair may agree without a motion."
    )
    parent_id: uuid.UUID | None = Field(description="A budget of a higher level this one belongs under.")
    subject_id: uuid.UUID | None = Field(description="The cycle, event or school it is for, at those levels.")


class CommitteeBudgetCreate(BudgetTermsInput):
    workspace_id: uuid.UUID
    hierarchy_level: BudgetHierarchyLevel
    currency: Currency


class CommitteeBudgetPut(BudgetTermsInput):
    pass


class PlannedLineInput(Strict):
    category: BudgetCategory
    description: ShortText
    amount_minor: AmountMinor
    is_admin_overhead: bool = Field(description="Counts towards the share of restricted money that pays running costs.")


class BudgetLinesPut(Strict):
    lines: list[PlannedLineInput] = Field(min_length=1, max_length=MAX_BUDGET_LINES)


class BudgetRatify(Strict):
    motion_id: uuid.UUID = Field(description="A finance motion the committee adopted and has not used before.")


class MotionChoice(Strict):
    motion_id: uuid.UUID | None = Field(description="The motion that authorizes this, where one is needed.")


class CommitteeBudgetQuery(CursorQuery):
    workspace_id: uuid.UUID | None = None
    status: BudgetStatus | None = None


class BudgetTotals(Strict):
    approved_minor: int
    variance_override_minor: int
    encumbered_minor: int
    disbursed_minor: int


class CommitteeBudgetSummary(Strict):
    id: uuid.UUID
    version: int
    workspace_id: uuid.UUID
    committee_name: str
    is_shared: bool = Field(description="Another committee showed it to you, so you see its figures and no more.")
    hierarchy_level: BudgetHierarchyLevel
    subject_id: uuid.UUID | None
    subject_name: str
    title: str
    currency: Currency
    starts_on: date
    ends_on: date
    status: BudgetStatus
    totals: BudgetTotals
    created_at: UtcDatetime
    updated_at: UtcDatetime


class CommitteeBudgetPage(CursorResponse):
    items: list[CommitteeBudgetSummary]


class GovernanceLineResponse(Strict):
    id: uuid.UUID
    version: int
    position: int
    category: BudgetCategory
    description: str
    currency: Currency
    is_admin_overhead: bool
    original_approved_minor: int
    approved_minor: int
    variance_override_minor: int
    encumbered_minor: int
    disbursed_minor: int
    cumulative_virement_out_minor: int


class CommitteeBudgetResponse(CommitteeBudgetSummary):
    minor_virement_max_minor: int
    parent_id: uuid.UUID | None
    parent_title: str | None = Field(description="Empty when you may not open the budget above.")
    prepared_by: PersonRef | None = Field(description="Empty for a budget another committee shares with you.")
    submitted_by: PersonRef | None
    submitted_at: UtcDatetime | None
    ratified_by: PersonRef | None
    ratified_at: UtcDatetime | None
    ratified_motion_id: uuid.UUID | None
    ratified_motion_title: str | None
    own_office: Office | None = Field(description="Your seat on its committee, which decides what you may do.")
    lines: list[GovernanceLineResponse]


# --- Choices --------------------------------------------------------------------------------------


class SubjectQuery(Strict):
    workspace_id: uuid.UUID
    level: BudgetHierarchyLevel
    search: Search = ""


class NamedChoice(Strict):
    id: uuid.UUID
    name: str


class NamedChoices(Strict):
    items: list[NamedChoice]


class UsablePool(Strict):
    id: uuid.UUID
    code: str
    name: str
    currency: Currency
    restriction: PoolRestriction


class UsablePools(Strict):
    items: list[UsablePool]


class UnusedMotionQuery(Strict):
    workspace_id: uuid.UUID


class UnusedMotion(Strict):
    id: uuid.UUID
    title: str
    adopted_at: UtcDatetime | None


class UnusedMotions(Strict):
    items: list[UnusedMotion]


class EventCeiling(Strict):
    """A committee's budget line for this event, for an event line to count against."""

    id: uuid.UUID
    committee_name: str
    budget_title: str
    category: BudgetCategory
    description: str
    currency: Currency
    headroom_minor: int


class EventCeilings(Strict):
    items: list[EventCeiling]


# --- Encumbrances ---------------------------------------------------------------------------------


class EncumbranceCreate(Strict):
    fund_pool_id: uuid.UUID
    source_type: EncumbranceSourceType
    source_id: uuid.UUID | None = Field(
        description="The record this is for. An allocation has to be named. Null when it is kept outside this system."
    )
    description: ShortText
    amount_minor: AmountMinor


class EncumbranceRelease(Strict):
    amount_minor: AmountMinor
    reason: Reason


class EncumbranceResponse(Strict):
    id: uuid.UUID
    version: int
    budget_line_id: uuid.UUID
    fund_pool_id: uuid.UUID
    fund_pool_code: str
    fund_pool_name: str
    currency: Currency
    source_type: EncumbranceSourceType
    source_id: uuid.UUID
    description: str
    original_minor: int
    remaining_minor: int
    disbursed_minor: int
    released_minor: int
    created_by: PersonRef
    created_at: UtcDatetime
    updated_at: UtcDatetime


class EncumbrancePage(CursorResponse):
    items: list[EncumbranceResponse]


class EncumbranceEventResponse(Strict):
    id: uuid.UUID
    kind: EncumbranceEventKind
    amount_minor: int
    reason: str
    recorded_by: PersonRef
    recorded_at: UtcDatetime


class EncumbranceEventPage(CursorResponse):
    items: list[EncumbranceEventResponse]


# --- Overrides and virements ----------------------------------------------------------------------


class OverrideCreate(Strict):
    amount_minor: AmountMinor
    reason: Reason


class OverrideResponse(Strict):
    id: uuid.UUID
    version: int
    budget_line_id: uuid.UUID
    amount_minor: int
    reason: str
    status: OverrideStatus
    requested_by: PersonRef
    requested_at: UtcDatetime
    approved_by: PersonRef | None
    approved_at: UtcDatetime | None
    ratified_motion_id: uuid.UUID | None


class OverridePage(CursorResponse):
    items: list[OverrideResponse]


class VirementCreate(Strict):
    source_line_id: uuid.UUID
    target_line_id: uuid.UUID
    amount_minor: AmountMinor
    reason: Reason


class VirementQuery(CursorQuery):
    budget_id: uuid.UUID | None = None


class VirementSide(Strict):
    line_id: uuid.UUID
    category: BudgetCategory
    description: str
    budget_id: uuid.UUID
    budget_title: str
    workspace_id: uuid.UUID
    committee_name: str


class VirementResponse(Strict):
    id: uuid.UUID
    version: int
    source: VirementSide
    target: VirementSide
    currency: Currency
    amount_minor: int
    reason: str
    tier: VirementTier
    status: VirementStatus
    proposed_by: PersonRef
    proposed_at: UtcDatetime
    approved_by: PersonRef | None
    approved_at: UtcDatetime | None
    ratified_motion_id: uuid.UUID | None
    accepted_by: PersonRef | None
    accepted_at: UtcDatetime | None
    executed_at: UtcDatetime | None


class VirementPage(CursorResponse):
    items: list[VirementResponse]
