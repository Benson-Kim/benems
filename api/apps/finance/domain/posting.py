"""Which accounts each kind of money movement is counted on. Every entry the server posts by itself starts here."""

from __future__ import annotations

from collections.abc import Mapping

from apps.finance.domain.enums import BudgetCategory, RecordKind, SupportKind
from apps.finance.domain.fx import (
    CASH_ACCOUNTS,
    FUNCTIONAL_CURRENCY,
    FX_RATE_SCALE,
    WIRE_FEE_ACCOUNT,
    LegSide,
    Settlement,
    implied_rate,
    position_account,
)
from apps.finance.domain.ledger import Line
from apps.platform.domain.money import Currency

CONTRIBUTIONS = "4010"
WITHDRAWALS_TO_CLASSIFY = "5820"
SUPPORT_PAID: Mapping[SupportKind, str] = {SupportKind.SCHOLARSHIP: "5110", SupportKind.SUPPORT: "5120"}
# A payment on an event says what was bought and not which account paid, so it is owed until someone settles it.
OWED = "2010"
EVENT_INCOME_DUE = "1250"
EVENT_INCOME = "4190"
OTHER_EVENT_COSTS = "5310"
EVENT_COSTS: Mapping[BudgetCategory, str] = {
    BudgetCategory.TRAVEL: "5210",
    BudgetCategory.ACCOMMODATION: "5210",
    BudgetCategory.MEALS: "5220",
    BudgetCategory.VENUE: "5220",
    BudgetCategory.MATERIALS: "5220",
    BudgetCategory.SUPPORT: "5120",
    BudgetCategory.OTHER: OTHER_EVENT_COSTS,
}
# Money could no longer be recorded if one of these stopped taking entries.
ALWAYS_NEEDED = frozenset(
    {
        *CASH_ACCOUNTS.values(),
        *SUPPORT_PAID.values(),
        *EVENT_COSTS.values(),
        *(position_account(currency) for currency in Currency),
        WIRE_FEE_ACCOUNT,
        CONTRIBUTIONS,
        WITHDRAWALS_TO_CLASSIFY,
        OWED,
        EVENT_INCOME_DUE,
        EVENT_INCOME,
    }
)


def _pair(currency: Currency, amount_minor: int, *, debit: str, credit: str) -> list[Line]:
    return [Line(debit, currency, debit_minor=amount_minor), Line(credit, currency, credit_minor=amount_minor)]


def deposit_lines(currency: Currency, amount_minor: int) -> list[Line]:
    return _pair(currency, amount_minor, debit=CASH_ACCOUNTS[currency], credit=CONTRIBUTIONS)


def withdrawal_lines(currency: Currency, amount_minor: int) -> list[Line]:
    return _pair(currency, amount_minor, debit=WITHDRAWALS_TO_CLASSIFY, credit=CASH_ACCOUNTS[currency])


def disbursement_lines(currency: Currency, amount_minor: int, support: SupportKind) -> list[Line]:
    return _pair(currency, amount_minor, debit=SUPPORT_PAID[support], credit=CASH_ACCOUNTS[currency])


def exchange_lines(settlement: Settlement) -> list[Line]:
    """Valued already: both sides of an exchange are worth the same, whatever the rates of the day say."""
    lines = []
    for leg in settlement.legs:
        amount = {"debit_minor" if leg.side == LegSide.DEBIT else "credit_minor": leg.amount_minor}
        same = leg.currency == FUNCTIONAL_CURRENCY
        rate = FX_RATE_SCALE if same else implied_rate(leg.amount_minor, leg.functional_minor)
        lines.append(Line(leg.account_code, leg.currency, **amount).valued(leg.functional_minor, rate))
    return lines


def event_record_lines(
    currency: Currency, amount_minor: int, kind: RecordKind, category: BudgetCategory | None
) -> list[Line]:
    if kind == RecordKind.INCOME:
        return _pair(currency, amount_minor, debit=EVENT_INCOME_DUE, credit=EVENT_INCOME)
    cost = EVENT_COSTS[category] if category is not None else OTHER_EVENT_COSTS
    return _pair(currency, amount_minor, debit=cost, credit=OWED)
