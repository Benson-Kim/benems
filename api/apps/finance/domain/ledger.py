"""Double entry: what an entry in the general ledger must satisfy, and how one is undone.

Amounts are whole minor units. Every line also carries its worth in the functional currency, which is what the
organization reports in, because amounts in two currencies cannot be added up.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from apps.finance.domain.errors import UnbalancedEntryError
from apps.finance.domain.rules import MAX_MINOR
from apps.platform.domain.errors import ValidationError

MAX_ACCOUNT_CODE = 24
MAX_ACCOUNT_NAME = 150
MIN_LINES = 2
MAX_LINES = 100
# A rate is what one minor unit is worth in minor units of the functional currency, times this scale.
FX_RATE_SCALE = 100_000_000
MAX_FX_RATE_SCALED = 10_000_000_000_000


class AccountCategory(StrEnum):
    ASSET = "ASSET"
    LIABILITY = "LIABILITY"
    NET_ASSETS = "NET_ASSETS"
    REVENUE = "REVENUE"
    EXPENSE = "EXPENSE"


class NormalBalance(StrEnum):
    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


class NetAssetClass(StrEnum):
    WITHOUT_DONOR_RESTRICTIONS = "WITHOUT_DONOR_RESTRICTIONS"
    WITH_DONOR_RESTRICTIONS = "WITH_DONOR_RESTRICTIONS"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class FunctionalExpenseClass(StrEnum):
    PROGRAMME_SERVICES = "PROGRAMME_SERVICES"
    MANAGEMENT_AND_GENERAL = "MANAGEMENT_AND_GENERAL"
    FUNDRAISING = "FUNDRAISING"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class JournalSourceKind(StrEnum):
    POOL_DEPOSIT = "POOL_DEPOSIT"
    POOL_WITHDRAWAL = "POOL_WITHDRAWAL"
    ALLOCATION_DISBURSEMENT = "ALLOCATION_DISBURSEMENT"
    EVENT_RECORD = "EVENT_RECORD"
    MANUAL_VOUCHER = "MANUAL_VOUCHER"
    REVERSAL = "REVERSAL"
    YEAR_END_CLOSE = "YEAR_END_CLOSE"
    FX_CONVERSION = "FX_CONVERSION"
    NET_ASSET_RELEASE = "NET_ASSET_RELEASE"
    SCHOLARSHIP_DISBURSEMENT = "SCHOLARSHIP_DISBURSEMENT"
    SCHOLARSHIP_REFUND = "SCHOLARSHIP_REFUND"
    VENDOR_INVOICE_ACCRUAL = "VENDOR_INVOICE_ACCRUAL"
    PAYMENT_EXECUTION = "PAYMENT_EXECUTION"
    IMPREST_ISSUANCE = "IMPREST_ISSUANCE"
    IMPREST_SETTLEMENT = "IMPREST_SETTLEMENT"
    SAFEGUARDING_VOUCHER = "SAFEGUARDING_VOUCHER"
    DONOR_PLEDGE_RECOGNITION = "DONOR_PLEDGE_RECOGNITION"
    DONOR_REMITTANCE_RECEIPT = "DONOR_REMITTANCE_RECEIPT"
    GRANT_OVERHEAD_ALLOCATION = "GRANT_OVERHEAD_ALLOCATION"
    GRANT_CLOSEOUT = "GRANT_CLOSEOUT"
    BANK_FEE_ADJUSTMENT = "BANK_FEE_ADJUSTMENT"
    RETURNED_PAYMENT_REVERSAL = "RETURNED_PAYMENT_REVERSAL"


# Entries that follow money in the fund pools. Any other either follows an event record or needs a voucher.
POOL_KINDS = frozenset(
    {
        JournalSourceKind.POOL_DEPOSIT,
        JournalSourceKind.POOL_WITHDRAWAL,
        JournalSourceKind.ALLOCATION_DISBURSEMENT,
        JournalSourceKind.FX_CONVERSION,
    }
)


class LedgerCurrency(StrEnum):
    """What the ledger can hold, which is more than a fund pool can."""

    KES = "KES"
    USD = "USD"
    EUR = "EUR"
    GBP = "GBP"


class VoucherStatus(StrEnum):
    DRAFT = "DRAFT"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    POSTED = "POSTED"
    CANCELLED = "CANCELLED"


FUNCTIONAL_CURRENCY = LedgerCurrency.KES
INCREASED_BY: Mapping[AccountCategory, NormalBalance] = {
    AccountCategory.ASSET: NormalBalance.DEBIT,
    AccountCategory.EXPENSE: NormalBalance.DEBIT,
    AccountCategory.LIABILITY: NormalBalance.CREDIT,
    AccountCategory.NET_ASSETS: NormalBalance.CREDIT,
    AccountCategory.REVENUE: NormalBalance.CREDIT,
}


@dataclass(frozen=True, slots=True)
class Line:
    """One side of an entry, by the account's code. Exactly one of debit and credit is above zero."""

    account: str
    currency: LedgerCurrency
    debit_minor: int = 0
    credit_minor: int = 0
    functional_debit_minor: int = 0
    functional_credit_minor: int = 0
    fx_rate_scaled: int = FX_RATE_SCALE

    @property
    def amount_minor(self) -> int:
        return self.debit_minor + self.credit_minor

    @property
    def functional_minor(self) -> int:
        return self.functional_debit_minor + self.functional_credit_minor

    def valued(self, functional_minor: int, rate: int) -> Line:
        """The same line with its worth in the functional currency, on the side the amount is on."""
        is_debit = self.debit_minor > 0
        return replace(
            self,
            functional_debit_minor=functional_minor if is_debit else 0,
            functional_credit_minor=0 if is_debit else functional_minor,
            fx_rate_scaled=rate,
        )

    def swapped(self) -> Line:
        return replace(
            self,
            debit_minor=self.credit_minor,
            credit_minor=self.debit_minor,
            functional_debit_minor=self.functional_credit_minor,
            functional_credit_minor=self.functional_debit_minor,
        )


def _one_side(debit: int, credit: int) -> bool:
    return (debit == 0 and 0 < credit <= MAX_MINOR) or (credit == 0 and 0 < debit <= MAX_MINOR)


def check_amounts_balance(lines: Sequence[Line]) -> None:
    """What a person can get right or wrong when writing an entry, before anything is valued."""
    if not MIN_LINES <= len(lines) <= MAX_LINES:
        raise UnbalancedEntryError(f"An entry has between {MIN_LINES} and {MAX_LINES} lines.")
    if not all(_one_side(line.debit_minor, line.credit_minor) for line in lines):
        raise UnbalancedEntryError("Each line is either a debit or a credit, above zero and not too large to record.")
    difference: defaultdict[LedgerCurrency, int] = defaultdict(int)
    for line in lines:
        difference[line.currency] += line.debit_minor - line.credit_minor
    uneven = sorted(currency.value for currency, amount in difference.items() if amount)
    if uneven:
        raise UnbalancedEntryError(f"Debits and credits differ in {', '.join(uneven)}.")


def check_balanced(lines: Sequence[Line]) -> None:
    """Everything the ledger asks of an entry that is about to be posted."""
    check_amounts_balance(lines)
    for line in lines:
        if not _one_side(line.functional_debit_minor, line.functional_credit_minor):
            raise UnbalancedEntryError(f"A line is worth too little or too much in {FUNCTIONAL_CURRENCY} to record.")
        if (line.debit_minor > 0) != (line.functional_debit_minor > 0):
            raise UnbalancedEntryError(f"A line and its worth in {FUNCTIONAL_CURRENCY} are on different sides.")
        if not 0 < line.fx_rate_scaled <= MAX_FX_RATE_SCALED:
            raise ValidationError("This exchange rate cannot be recorded.")
        if line.currency == FUNCTIONAL_CURRENCY and (line.fx_rate_scaled, line.functional_minor) != (
            FX_RATE_SCALE,
            line.amount_minor,
        ):
            raise UnbalancedEntryError(f"An amount in {FUNCTIONAL_CURRENCY} is worth exactly itself.")
    if sum(line.functional_debit_minor - line.functional_credit_minor for line in lines):
        raise UnbalancedEntryError(f"Debits and credits differ once valued in {FUNCTIONAL_CURRENCY}.")


def worth(amount_minor: int, rate: int) -> int:
    """Rounded half to even, so many roundings do not lean one way."""
    whole, rest = divmod(amount_minor * rate, FX_RATE_SCALE)
    twice = 2 * rest
    return whole + (twice > FX_RATE_SCALE or (twice == FX_RATE_SCALE and whole % 2 == 1))


def value_lines(lines: Sequence[Line], rates: Mapping[LedgerCurrency, int]) -> list[Line]:
    """Value lines that balance in their own currencies at one rate each.

    Each line is rounded by itself, so a currency's lines may differ by a few minor units once valued. The largest
    line on the short side takes the difference, where it matters least."""
    check_amounts_balance(lines)
    valued = [line.valued(worth(line.amount_minor, rates[line.currency]), rates[line.currency]) for line in lines]
    for currency in {line.currency for line in lines}:
        own = [place for place, line in enumerate(valued) if line.currency == currency]
        short = sum(valued[place].functional_debit_minor - valued[place].functional_credit_minor for place in own)
        if short:
            candidates = [place for place in own if (valued[place].credit_minor > 0) == (short > 0)]
            largest = max(candidates, key=lambda place: valued[place].amount_minor)
            line = valued[largest]
            valued[largest] = line.valued(line.functional_minor + abs(short), line.fx_rate_scaled)
    check_balanced(valued)
    return valued


def contra_lines(lines: Iterable[Line]) -> list[Line]:
    """The entry that undoes this one: every line in its place with debit and credit swapped, at the same worth."""
    return [line.swapped() for line in lines]
