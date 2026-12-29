from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any, ClassVar

from pydantic import Field, StringConstraints, model_validator

from apps.finance.api.schemas import AmountMinor, Patch, PersonRef, Reason, ShortText, UtcDatetime
from apps.finance.domain import ledger, periods
from apps.finance.domain.ledger import (
    AccountCategory,
    FunctionalExpenseClass,
    JournalSourceKind,
    LedgerCurrency,
    NetAssetClass,
    NormalBalance,
    VoucherStatus,
)
from apps.finance.domain.periods import FiscalPeriodStatus
from apps.identity.api.endpoints import CursorResponse, text
from apps.identity.api.schemas import CursorQuery, Strict

AccountCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_upper=True, max_length=ledger.MAX_ACCOUNT_CODE, pattern=r"^[0-9]{4}(-[A-Za-z0-9]+)?$"
    ),
]
AccountName = Annotated[str, text(ledger.MAX_ACCOUNT_NAME, required=True)]
YearName = Annotated[str, text(32, required=True)]
ReopenHours = Annotated[int, Field(ge=1, le=periods.MAX_REOPEN_HOURS, strict=True)]
Total = Annotated[int, Field(ge=0, description="In minor units.")]
_DIGITS = r"^[0-9]+$"
_AS_TEXT = "As text, because a sum can be larger than a JSON number holds exactly."
SumText = Annotated[str, Field(pattern=_DIGITS, description=f"In minor units. {_AS_TEXT}")]
FunctionalSumText = Annotated[
    str, Field(pattern=_DIGITS, description=f"Worth in minor units of the functional currency. {_AS_TEXT}")
]
FunctionalTotal = Annotated[int, Field(ge=0, description="Worth in minor units of the functional currency.")]


# --- Accounts -------------------------------------------------------------------------------------


class AccountCreate(Strict):
    code: AccountCode
    name: AccountName
    account_type: AccountCategory
    normal_balance: NormalBalance | None = Field(
        default=None, description="The side that increases it. Left out, it is the usual side for its type."
    )
    parent_id: uuid.UUID | None = None
    net_asset_class: NetAssetClass = NetAssetClass.NOT_APPLICABLE
    functional_expense_class: FunctionalExpenseClass = FunctionalExpenseClass.NOT_APPLICABLE
    currency_lock: LedgerCurrency | None = Field(default=None, description="The only currency it takes, if any.")
    is_posting_allowed: bool = True


class AccountPatch(Patch):
    name: AccountName | None = None
    is_posting_allowed: bool | None = None


class AccountResponse(Strict):
    id: uuid.UUID
    version: int
    code: str
    name: str
    account_type: AccountCategory
    normal_balance: NormalBalance
    parent_id: uuid.UUID | None
    net_asset_class: NetAssetClass
    functional_expense_class: FunctionalExpenseClass
    currency_lock: LedgerCurrency | None
    is_posting_allowed: bool
    is_system_control: bool = Field(description="Only money moving in a fund pool changes it.")
    posting_refusal: str | None = Field(
        description="Why it can be neither opened to entries nor closed to them. Null when it can."
    )
    created_at: UtcDatetime
    updated_at: UtcDatetime


class AccountPage(CursorResponse):
    items: list[AccountResponse]


# --- Fiscal years and periods ---------------------------------------------------------------------


class FiscalYearCreate(Strict):
    name: YearName
    starts_on: date = Field(description="The first day of a month. The year is the twelve months from there.")


class PeriodReopenCreate(Strict):
    reason: Reason
    hours: ReopenHours = periods.DEFAULT_REOPEN_HOURS


class PeriodReopenResponse(Strict):
    id: uuid.UUID
    version: int
    fiscal_period_id: uuid.UUID
    reason: str
    hours: int
    requested_by: PersonRef
    requested_at: UtcDatetime
    approved_by: PersonRef | None
    approved_at: UtcDatetime | None
    expires_at: UtcDatetime | None


class PeriodStep(Strict):
    by: PersonRef
    at: UtcDatetime


class FiscalPeriodResponse(Strict):
    id: uuid.UUID
    version: int
    fiscal_year_id: uuid.UUID
    number: int = Field(description="1 to 12 are months; 13 takes the year's adjustments.")
    starts_on: date
    ends_on: date
    status: FiscalPeriodStatus
    takes_entries: bool = Field(description="Whether daily entries are taken now.")
    soft_closed: PeriodStep | None
    close_requested: PeriodStep | None
    hard_closed: PeriodStep | None
    reopen_expires_at: UtcDatetime | None
    reopen_requests: list[PeriodReopenResponse] = Field(description="Those still waiting for a second person.")


class FiscalYearResponse(Strict):
    id: uuid.UUID
    version: int
    name: str
    starts_on: date
    ends_on: date
    periods: list[FiscalPeriodResponse]


class FiscalYearPage(CursorResponse):
    items: list[FiscalYearResponse]


# --- Vouchers and entries -------------------------------------------------------------------------


class VoucherLine(Strict):
    account_id: uuid.UUID
    currency: LedgerCurrency
    debit_minor: AmountMinor | None = None
    credit_minor: AmountMinor | None = None

    @model_validator(mode="after")
    def _one_side(self) -> VoucherLine:
        if (self.debit_minor is None) == (self.credit_minor is None):
            raise ValueError("Give each line either a debit or a credit.")
        return self


VoucherLines = Annotated[list[VoucherLine], Field(min_length=1, max_length=ledger.MAX_LINES)]


class VoucherCreate(Strict):
    description: ShortText
    fiscal_period_id: uuid.UUID
    accounting_date: date
    committee_id: uuid.UUID | None = Field(default=None, description="Whose money it is about, if one committee's.")
    is_safeguarding_sealed: bool = Field(
        default=False, description="Shown only to people cleared for safeguarding matters."
    )
    lines: VoucherLines


class VoucherPatch(Patch):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({"committee_id"})

    description: ShortText | None = None
    fiscal_period_id: uuid.UUID | None = None
    accounting_date: date | None = None
    committee_id: uuid.UUID | None = None
    is_safeguarding_sealed: bool | None = None
    lines: VoucherLines | None = Field(default=None, description="Replaces every line.")

    def changes(self) -> dict[str, Any]:
        return self.sent("description", "fiscal_period_id", "accounting_date", "committee_id", "is_safeguarding_sealed")


class VoucherCancel(Strict):
    reason: Reason


class VoucherApproval(Strict):
    """A voucher that undoes an entry is refused without both: send where its entry was shown to be undone."""

    fiscal_period_id: uuid.UUID | None = None
    accounting_date: date | None = None


class ReversalCreate(Strict):
    reason: Reason


class LineResponse(Strict):
    account_id: uuid.UUID
    account_code: str
    account_name: str
    currency: LedgerCurrency
    debit_minor: Total
    credit_minor: Total


class PostedLineResponse(LineResponse):
    functional_debit_minor: FunctionalTotal
    functional_credit_minor: FunctionalTotal
    fx_rate_scaled: int = Field(description="Worth of one minor unit in the functional currency, times 100000000.")


class VoucherQuery(CursorQuery):
    status: VoucherStatus | None = None
    committee_id: uuid.UUID | None = None


class VoucherResponse(Strict):
    id: uuid.UUID
    version: int
    description: str
    status: VoucherStatus
    fiscal_period_id: uuid.UUID | None
    accounting_date: date | None
    committee_id: uuid.UUID | None
    is_safeguarding_sealed: bool
    reverses_batch_id: uuid.UUID | None = Field(description="Set when approving it undoes this entry.")
    batch_id: uuid.UUID | None = Field(description="Its entry in the ledger, once approved.")
    lines: list[LineResponse]
    prepared_by: PersonRef
    prepared_at: UtcDatetime
    submitted_at: UtcDatetime | None
    approved_by: PersonRef | None
    approved_at: UtcDatetime | None
    cancelled_by: PersonRef | None
    cancelled_at: UtcDatetime | None
    cancel_reason: str


class VoucherPage(CursorResponse):
    items: list[VoucherResponse]


class BatchQuery(CursorQuery):
    fiscal_period_id: uuid.UUID | None = None
    committee_id: uuid.UUID | None = None


class ReversalTarget(Strict):
    fiscal_period_id: uuid.UUID
    period_number: int
    period_starts_on: date
    period_ends_on: date
    accounting_date: date


class BatchResponse(Strict):
    id: uuid.UUID
    source_kind: JournalSourceKind
    description: str
    fiscal_period_id: uuid.UUID
    accounting_date: date
    committee_id: uuid.UUID | None
    is_safeguarding_sealed: bool
    voucher_id: uuid.UUID | None
    reverses_batch_id: uuid.UUID | None
    reversed_by_batch_id: uuid.UUID | None
    reversal_voucher_id: uuid.UUID | None = Field(
        description="A request to undo it that waits for approval. There can be only one."
    )
    reversal_target: ReversalTarget | None = Field(
        description="Where a reversal would be counted if it were approved now. Null when there can be none."
    )
    reversal_refusal: str | None = Field(description="Why it cannot be reversed here.")
    posted_by: PersonRef
    posted_at: UtcDatetime
    lines: list[PostedLineResponse]


class BatchPage(CursorResponse):
    items: list[BatchResponse]


# --- Trial balance --------------------------------------------------------------------------------


class TrialBalanceQuery(Strict):
    as_of: date | None = Field(default=None, description="Today when left out.")


class TrialBalanceRow(Strict):
    account_id: uuid.UUID
    account_code: str
    account_name: str
    account_type: AccountCategory
    normal_balance: NormalBalance
    currency: LedgerCurrency
    debit_minor: SumText
    credit_minor: SumText
    functional_debit_minor: FunctionalSumText
    functional_credit_minor: FunctionalSumText


class TrialBalanceResponse(Strict):
    as_of: date
    functional_currency: LedgerCurrency
    rows: list[TrialBalanceRow]
    functional_debit_minor: FunctionalSumText
    functional_credit_minor: FunctionalSumText
    leaves_out_sealed: bool = Field(
        description="Whether entries sealed for safeguarding are left out, because the reader is not cleared for them. "
        "The same for every day, whether there are any or not."
    )
