from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from pydantic import Field

from apps.finance.api.schemas import AmountMinor, PersonRef, Reason, Reference, UtcDatetime
from apps.finance.domain import rules
from apps.finance.domain.enums import FxTransferStatus
from apps.finance.domain.fx import MAX_FX_RATE_SCALED, MAX_QUOTE_SOURCE
from apps.identity.api.endpoints import CursorResponse, text
from apps.identity.api.schemas import CursorQuery, Strict
from apps.platform.domain.money import Currency

RateScaled = Annotated[
    int,
    Field(
        gt=0,
        le=MAX_FX_RATE_SCALED,
        strict=True,
        description="How much of the quote currency one unit of the base currency buys, times 100,000,000.",
    ),
]
FeeMinor = Annotated[
    int, Field(ge=0, le=rules.MAX_MINOR, strict=True, description="In minor units: cents of the currency.")
]


class FxQuoteQuery(CursorQuery):
    base_currency: Currency | None = None
    quote_currency: Currency | None = None
    in_use: bool = Field(default=False, description="Only the rate in use for each pair of currencies.")


class FxQuoteCreate(Strict):
    base_currency: Currency
    quote_currency: Currency
    rate_scaled: RateScaled
    effective_date: date = Field(description="The day the rate was published for, today or earlier.")
    quote_source: Annotated[str, text(MAX_QUOTE_SOURCE, required=True)]


class FxQuoteResponse(Strict):
    id: uuid.UUID
    version: int
    base_currency: Currency
    quote_currency: Currency
    rate_scaled: int
    effective_date: date
    quote_source: str
    prior_rate_scaled: int | None = Field(description="The rate it was compared with, if there was one.")
    needs_approval: bool
    is_in_use: bool = Field(
        description="Whether it is the latest rate for its currencies that does not wait for a second person."
    )
    is_current: bool = Field(description="Whether it is recent enough to value money today.")
    in_use_rate_scaled: int | None = Field(description="The rate in use for these currencies at the moment, if any.")
    reviewed_rate_scaled: int | None = Field(
        description="The last rate for these currencies that a second person approved, if any. "
        "A new rate that is far from it waits for a second person as well."
    )
    recorded_by: PersonRef
    recorded_at: UtcDatetime
    approved_by: PersonRef | None
    approved_at: UtcDatetime | None
    rejected_by: PersonRef | None = Field(description="Whoever turned it down. It is then never used.")
    rejected_at: UtcDatetime | None
    rejection_reason: str


class FxQuotePage(CursorResponse):
    items: list[FxQuoteResponse]


class FxQuoteReject(Strict):
    reason: Reason


class FxTransferCreate(Strict):
    source_pool_id: uuid.UUID
    dest_pool_id: uuid.UUID
    rate_quote_id: uuid.UUID = Field(description="The rate the figures were worked out with. It must be in use still.")
    functional_quote_id: uuid.UUID | None = Field(
        default=None,
        description="The rate from the source currency to shillings the figures were worked out with. "
        "Needed when neither pool holds shillings, and refused otherwise.",
    )
    source_debited_minor: AmountMinor
    source_wire_fee_minor: FeeMinor = 0
    intermediary_fee_minor: FeeMinor = 0
    dest_receiving_fee_minor: FeeMinor = 0
    reference: Reference = ""


class FxTransferCancel(Strict):
    reason: Reason


class FxTransferResponse(Strict):
    id: uuid.UUID
    version: int
    status: FxTransferStatus
    source_pool_id: uuid.UUID
    source_pool_code: str
    source_currency: Currency
    dest_pool_id: uuid.UUID
    dest_pool_code: str
    dest_currency: Currency
    rate_quote_id: uuid.UUID
    rate_scaled: int
    functional_rate_scaled: int | None = Field(
        description="What the source currency is worth in shillings, when neither pool holds shillings."
    )
    rate_effective_date: date = Field(description="The day its rate was published for.")
    corrected_rate_scaled: int | None = Field(
        description="The rate that has replaced its rate for the same day, if one has. "
        "It can then no longer be approved, and whoever settles it compares the amount with the bank."
    )
    corrected_functional_rate_scaled: int | None = Field(
        description="The same for the rate that values it in shillings."
    )
    is_rate_current: bool = Field(
        description="Whether its rates are recent enough to approve or settle it. If not, it can only be cancelled."
    )
    source_debited_minor: int
    source_wire_fee_minor: int
    intermediary_fee_minor: int
    net_converted_minor: int
    gross_dest_minor: int
    dest_receiving_fee_minor: int
    settled_dest_minor: int
    reference: str
    initiated_by: PersonRef
    initiated_at: UtcDatetime
    approved_by: PersonRef | None
    approved_at: UtcDatetime | None
    settled_by: PersonRef | None
    settled_at: UtcDatetime | None
    cancelled_by: PersonRef | None
    cancelled_at: UtcDatetime | None
    cancel_reason: str
    journal_batch_id: uuid.UUID | None = Field(description="Its entry in the general ledger, once it is settled.")


class FxTransferPage(CursorResponse):
    items: list[FxTransferResponse]


class FxLotQuery(CursorQuery):
    spent: bool = Field(default=False, description="Include lots with no money left.")


class FxLotResponse(Strict):
    """Money that came into a pool at one moment, and what it cost."""

    id: uuid.UUID
    fund_pool_id: uuid.UUID
    currency: Currency
    origin_currency: Currency
    movement_id: uuid.UUID | None = Field(
        description="The movement that brought it. None for money the pool held before costs were kept."
    )
    acquired_on: date
    acquired_lot_minor: int
    acquired_origin_basis_minor: int
    acquired_functional_kes_minor: int
    remaining_lot_minor: int
    remaining_origin_basis_minor: int
    remaining_functional_kes_minor: int


class FxLotPage(CursorResponse):
    items: list[FxLotResponse]
