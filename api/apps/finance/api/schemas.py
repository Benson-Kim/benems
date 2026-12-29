from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any, ClassVar

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from apps.finance.domain import rules
from apps.finance.domain.budget_governance import BPS, PoolRestrictionSpec, RestrictionKind
from apps.finance.domain.enums import (
    AllocationStatus,
    BudgetCategory,
    MovementKind,
    RecipientKind,
    RecordKind,
    SupportKind,
    WithdrawalStatus,
)
from apps.identity.api.endpoints import Changes, CursorResponse, text
from apps.identity.api.schemas import CursorQuery, Strict
from apps.platform.domain.money import Currency

UtcDatetime = Annotated[datetime, AfterValidator(lambda value: value.astimezone(UTC))]
AmountMinor = Annotated[
    int, Field(gt=0, le=rules.MAX_MINOR, strict=True, description="In minor units: cents of the currency.")
]
PoolCode = Annotated[str, text(rules.MAX_POOL_CODE, required=True)]
PoolName = Annotated[str, text(rules.MAX_POOL_NAME, required=True)]
ShortText = Annotated[str, text(rules.MAX_TEXT, required=True)]
Counterparty = Annotated[str, text(rules.MAX_COUNTERPARTY, required=True)]
Reference = Annotated[str, text(rules.MAX_REFERENCE)]
NeedLabel = Annotated[str, text(rules.MAX_NEED, required=True)]
AllocationText = Annotated[str, text(rules.MAX_ALLOCATION_TEXT, required=True)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=rules.MAX_TEXT)]
Headcount = Annotated[int, Field(gt=0, le=rules.MAX_RECIPIENTS, strict=True)]


class Patch(Changes):
    """A partial update whose ``CLEARABLE`` fields may be sent as null."""

    CLEARABLE: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _null_only_where_it_clears(self) -> Patch:
        empty = {name for name in self.model_fields_set if getattr(self, name) is None} - self.CLEARABLE
        if empty:
            raise ValueError(f"These fields cannot be empty: {', '.join(sorted(empty))}.")
        return self


class PersonRef(Strict):
    id: uuid.UUID
    name: str


class ArchivableQuery(CursorQuery):
    archived: bool = False


# --- Fund pools -----------------------------------------------------------------------------------


class PoolRestriction(Strict):
    """What the money may be used for, fixed when the pool is opened. An empty list or date sets no limit."""

    kind: RestrictionKind = RestrictionKind.UNRESTRICTED
    allowed_committee_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    allowed_categories: list[BudgetCategory] = Field(default_factory=list, max_length=20)
    max_admin_overhead_bps: int | None = Field(
        default=None, ge=0, le=BPS, strict=True, description="In hundredths of a percent of what came in."
    )
    available_from: date | None = None
    expires_on: date | None = None

    def spec(self) -> PoolRestrictionSpec:
        return PoolRestrictionSpec(
            self.kind,
            frozenset(self.allowed_committee_ids),
            frozenset(self.allowed_categories),
            self.max_admin_overhead_bps,
            self.available_from,
            self.expires_on,
        )


class FundPoolCreate(Strict):
    code: PoolCode
    name: PoolName
    currency: Currency
    restriction: PoolRestriction = Field(default_factory=PoolRestriction)


class FundPoolPatch(Patch):
    code: PoolCode | None = None
    name: PoolName | None = None


class FundPoolDeposit(Strict):
    amount_minor: AmountMinor
    reference: Reference = ""


class FundPoolResponse(Strict):
    id: uuid.UUID
    version: int
    code: str
    name: str
    currency: Currency
    balance_minor: int
    encumbered_minor: int = Field(description="Promised to committees and not paid yet. Nothing else can use it.")
    restriction: PoolRestriction
    archived_at: UtcDatetime | None
    archive_reason: str
    created_at: UtcDatetime
    updated_at: UtcDatetime


class FundPoolPage(CursorResponse):
    items: list[FundPoolResponse]


class WithdrawalCreate(Strict):
    amount_minor: AmountMinor
    purpose: ShortText
    reference: Reference = ""


class WithdrawalApprove(Strict):
    note: Annotated[str, text(rules.MAX_TEXT)] = ""


class WithdrawalReject(Strict):
    note: Reason


class WithdrawalResponse(Strict):
    id: uuid.UUID
    version: int
    fund_pool_id: uuid.UUID
    currency: Currency
    amount_minor: int
    purpose: str
    reference: str
    status: WithdrawalStatus
    requested_by: PersonRef
    requested_at: UtcDatetime
    decided_by: PersonRef | None = Field(description="Whoever approved or rejected it.")
    decided_at: UtcDatetime | None
    decision_note: str
    executed_by: PersonRef | None
    executed_at: UtcDatetime | None


class WithdrawalPage(CursorResponse):
    items: list[WithdrawalResponse]


class CostBasis(Strict):
    """What part of a payment cost in the currency its money came from."""

    origin_currency: Currency
    origin_basis_minor: int
    functional_kes_minor: int


class PoolMovementResponse(Strict):
    id: uuid.UUID
    transfer_group_id: uuid.UUID
    kind: MovementKind
    currency: Currency
    delta_minor: int
    reference: str
    allocation_id: uuid.UUID | None
    withdrawal_id: uuid.UUID | None
    fx_transfer_id: uuid.UUID | None
    cost_basis: list[CostBasis] = Field(description="For money that left the pool, by where it came from.")
    recorded_by: PersonRef
    recorded_at: UtcDatetime


class PoolMovementPage(CursorResponse):
    items: list[PoolMovementResponse]


# --- Budget lines and financial records -----------------------------------------------------------


class BudgetLineCreate(Strict):
    category: BudgetCategory
    description: ShortText
    currency: Currency
    planned_minor: AmountMinor
    governance_line_id: uuid.UUID | None = Field(
        default=None, description="A committee's budget line for this event, which payments here then count against."
    )


class BudgetLinePatch(Patch):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"governance_line_id"})

    category: BudgetCategory | None = None
    description: ShortText | None = None
    planned_minor: AmountMinor | None = None
    governance_line_id: uuid.UUID | None = None


class BudgetLineResponse(Strict):
    id: uuid.UUID
    version: int
    event_id: uuid.UUID
    category: BudgetCategory
    description: str
    currency: Currency
    planned_minor: int
    governance_line_id: uuid.UUID | None
    archived_at: UtcDatetime | None
    archive_reason: str
    created_at: UtcDatetime
    updated_at: UtcDatetime


class BudgetLinePage(CursorResponse):
    items: list[BudgetLineResponse]


class FinancialRecordCreate(Strict):
    kind: RecordKind
    description: ShortText
    counterparty: Counterparty
    reference: Reference = ""
    currency: Currency
    amount_minor: AmountMinor
    occurred_on: date
    budget_line_id: uuid.UUID | None = None
    receipt_document_id: uuid.UUID | None = None


class FinancialRecordPatch(Patch):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"budget_line_id"})

    kind: RecordKind | None = None
    description: ShortText | None = None
    counterparty: Counterparty | None = None
    reference: Reference | None = None
    currency: Currency | None = Field(
        default=None, description="Send it with a budget line in another currency, together with the new amount."
    )
    amount_minor: AmountMinor | None = None
    occurred_on: date | None = None
    budget_line_id: uuid.UUID | None = None
    receipt_document_id: uuid.UUID | None = Field(
        default=None, description="A checked receipt of this event. It can be replaced but not taken away."
    )


class FinancialRecordResponse(Strict):
    id: uuid.UUID
    version: int
    event_id: uuid.UUID
    budget_line_id: uuid.UUID | None
    kind: RecordKind
    description: str
    counterparty: str
    reference: str
    currency: Currency
    amount_minor: int
    occurred_on: date
    receipt_document_id: uuid.UUID | None
    archived_at: UtcDatetime | None
    archive_reason: str
    created_at: UtcDatetime
    updated_at: UtcDatetime


class FinancialRecordPage(CursorResponse):
    items: list[FinancialRecordResponse]


class EventMovementResponse(Strict):
    """Money paid on an event. It never says which fund pool paid."""

    id: uuid.UUID
    kind: MovementKind
    currency: Currency
    delta_minor: int
    reference: str
    allocation_id: uuid.UUID
    recorded_by: PersonRef
    recorded_at: UtcDatetime


class EventMovementPage(CursorResponse):
    items: list[EventMovementResponse]


# --- Allocations ----------------------------------------------------------------------------------


class AllocationRecipientInput(Strict):
    """Name one recipient: a student by id, or a school or a need with a count of people."""

    kind: RecipientKind
    beneficiary_id: uuid.UUID | None = None
    school_id: uuid.UUID | None = None
    need_label: NeedLabel | None = None
    recipient_count: Headcount | None = None

    def recipient(self) -> rules.Recipient:
        return rules.Recipient(
            self.kind, self.beneficiary_id, self.school_id, self.need_label or "", self.recipient_count
        )


class AllocationCreate(Strict):
    recipient: AllocationRecipientInput
    support_kind: SupportKind
    description: AllocationText
    currency: Currency
    amount_minor: AmountMinor
    budget_line_id: uuid.UUID | None = None


class AllocationPatch(Patch):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"budget_line_id"})

    recipient: AllocationRecipientInput | None = Field(
        default=None, description="Send the description again when this changes."
    )
    support_kind: SupportKind | None = None
    description: AllocationText | None = None
    currency: Currency | None = None
    amount_minor: AmountMinor | None = None
    budget_line_id: uuid.UUID | None = None

    def changes(self) -> dict[str, Any]:
        return self.sent("support_kind", "description", "currency", "amount_minor", "budget_line_id")


class AllocationWithdrawApproval(Strict):
    reason: Reason


class AllocationDisburse(Strict):
    fund_pool_id: uuid.UUID
    reference: Reference = ""


class AllocationRecipient(Strict):
    kind: RecipientKind
    beneficiary_id: uuid.UUID | None
    merged_into_id: uuid.UUID | None = Field(description="The record kept when the student's record was merged.")
    school_id: uuid.UUID | None
    need_label: str
    recipient_count: int | None
    name: str = Field(description="The student, the school or the need, for showing in a list.")
    code: str = Field(description="The student's code; empty for a school or a need.")


class AllocationStep(Strict):
    by: PersonRef
    at: UtcDatetime


class AllocationWithdrawnApproval(AllocationStep):
    reason: str


class AllocationPayment(AllocationStep):
    reference: str


class AllocationResponse(Strict):
    id: uuid.UUID
    version: int
    event_id: uuid.UUID
    budget_line_id: uuid.UUID | None
    recipient: AllocationRecipient
    support_kind: SupportKind
    description: str
    currency: Currency
    amount_minor: int
    status: AllocationStatus
    drafted_by: list[PersonRef]
    approval: AllocationStep | None
    withdrawn_approval: AllocationWithdrawnApproval | None
    payment: AllocationPayment | None
    archived_at: UtcDatetime | None
    archive_reason: str
    created_at: UtcDatetime
    updated_at: UtcDatetime


class AllocationPage(CursorResponse):
    items: list[AllocationResponse]
