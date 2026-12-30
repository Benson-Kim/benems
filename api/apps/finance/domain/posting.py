"""Which accounts each kind of money movement is counted on. Every entry the server posts by itself starts here."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from apps.finance.domain.enums import BudgetCategory, RecordKind, SupportKind
from apps.finance.domain.fx import (
    CASH_ACCOUNTS,
    FUNCTIONAL_CURRENCY,
    FX_RATE_SCALE,
    WIRE_FEE_ACCOUNT,
    Basis,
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
EXCHANGE_GAINS = "4410"
EXCHANGE_LOSSES = "5795"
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
        EXCHANGE_GAINS,
        EXCHANGE_LOSSES,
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


def _valued(account: str, currency: Currency, amount_minor: int, worth: int, *, is_debit: bool) -> Line:
    line = Line(account, currency, **{"debit_minor" if is_debit else "credit_minor": amount_minor})
    rate = FX_RATE_SCALE if currency == FUNCTIONAL_CURRENCY else implied_rate(amount_minor, worth)
    return line.valued(worth, rate)


def _difference(currency: Currency, amount_minor: int, *, debit_worth: int, credit_worth: int, on: str) -> list[Line]:
    """What the bank and the other side of an entry differ by in shillings, counted on the account ``on``.

    An amount in shillings has to be worth itself, and each currency has to balance, so the difference passes through
    the position accounts. Together they are worth nothing afterwards, as after an exchange."""
    position, difference = position_account(currency), credit_worth - debit_worth
    in_shillings = position_account(FUNCTIONAL_CURRENCY)
    debit, credit = (in_shillings, on) if difference > 0 else (on, in_shillings)
    return [
        _valued(position, currency, amount_minor, debit_worth, is_debit=True),
        _valued(position, currency, amount_minor, credit_worth, is_debit=False),
        _valued(debit, FUNCTIONAL_CURRENCY, abs(difference), abs(difference), is_debit=True),
        _valued(credit, FUNCTIONAL_CURRENCY, abs(difference), abs(difference), is_debit=False),
    ]


def booked_cost(cost_minor: int) -> int:
    """What lots cost, as the bank account counts it: a line is worth something, however little it was."""
    return max(cost_minor, 1)


def at_cost(lines: Sequence[Line], currency: Currency, cost_minor: int) -> list[Line]:
    """Take a payment out of the bank account at what the money cost, not at what it is worth on the day.

    The payment itself keeps the worth of its day, and the difference is a gain or a loss on exchange."""
    [paid] = [line for line in lines if line.account == CASH_ACCOUNTS[currency] and line.credit_minor]
    amount, worth, cost = paid.credit_minor, paid.functional_credit_minor, booked_cost(cost_minor)
    if worth == cost:
        return list(lines)
    return [
        *(_valued(paid.account, currency, amount, cost, is_debit=False) if line is paid else line for line in lines),
        *_difference(
            currency,
            amount,
            debit_worth=cost,
            credit_worth=worth,
            on=EXCHANGE_GAINS if worth > cost else EXCHANGE_LOSSES,
        ),
    ]


@dataclass(frozen=True, slots=True)
class PaymentPosted:
    """What the entry of a payment says, as far as a refund needs it."""

    spent_on: str
    amount_minor: int
    worth_minor: int
    # A payment with neither a gain nor a loss may be refunded in parts that round differently.
    difference_on: str

    @classmethod
    def of(cls, lines: Sequence[Line]) -> PaymentPosted:
        spent = lines[0]
        counted = {line.account for line in lines}
        return cls(
            spent.account,
            spent.debit_minor,
            spent.functional_debit_minor,
            EXCHANGE_LOSSES if EXCHANGE_LOSSES in counted else EXCHANGE_GAINS,
        )


def refund_lines(
    payment: PaymentPosted, currency: Currency, amount_minor: int, *, returned: Basis, cost_minor: int
) -> list[Line]:
    """Undo a payment, or a part of it, at the figures it was posted with, whatever the rate is today.

    ``returned`` is what earlier refunds took back: the amount, and what it was worth. Each refund takes its share of
    what is left, so once all the money is back every account stands where it stood before the payment."""
    paid = Basis(payment.amount_minor, payment.amount_minor, payment.worth_minor)
    worth, cost = paid.minus(returned).share(amount_minor).functional_minor, booked_cost(cost_minor)
    lines = [
        _valued(CASH_ACCOUNTS[currency], currency, amount_minor, cost, is_debit=True),
        _valued(payment.spent_on, currency, amount_minor, worth, is_debit=False),
    ]
    if worth == cost:
        return lines
    return [
        *lines,
        *_difference(currency, amount_minor, debit_worth=worth, credit_worth=cost, on=payment.difference_on),
    ]


def event_record_lines(
    currency: Currency, amount_minor: int, kind: RecordKind, category: BudgetCategory | None
) -> list[Line]:
    if kind == RecordKind.INCOME:
        return _pair(currency, amount_minor, debit=EVENT_INCOME_DUE, credit=EVENT_INCOME)
    cost = EVENT_COSTS[category] if category is not None else OTHER_EVENT_COSTS
    return _pair(currency, amount_minor, debit=cost, credit=OWED)
