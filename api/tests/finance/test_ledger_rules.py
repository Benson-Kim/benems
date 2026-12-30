"""Double entry, exchange rounding and fiscal periods, without a database."""

from __future__ import annotations

import itertools
import json
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from apps.finance.api import ledger_presenters
from apps.finance.db import chart, row_access
from apps.finance.domain import ledger, periods, posting
from apps.finance.domain.enums import BudgetCategory, SupportKind
from apps.finance.domain.errors import InvalidTransitionError, PeriodClosedError, UnbalancedEntryError
from apps.finance.domain.fx import CASH_ACCOUNTS, FX_RATE_SCALE, compute_fx_settlement, convert_minor
from apps.finance.domain.ledger import JournalSourceKind, Line
from apps.finance.domain.periods import FiscalPeriodStatus, Period, Slot
from apps.finance.models import ChartOfAccount
from apps.finance.selectors.ledger import BalanceRow, TrialBalance
from apps.identity.domain.policy import RULES, Action
from apps.platform.domain.errors import ValidationError
from apps.platform.domain.money import Currency

KES, USD = Currency.KES, Currency.USD
NOW = datetime(2026, 3, 10, 9, tzinfo=UTC)
MILLISECOND = timedelta(milliseconds=1)
OPEN, SOFT, HARD = FiscalPeriodStatus.OPEN, FiscalPeriodStatus.SOFT_CLOSE, FiscalPeriodStatus.HARD_CLOSED


def debit(amount: int, currency: Currency = KES, account: str = "5310") -> Line:
    return Line(account, currency, debit_minor=amount)


def credit(amount: int, currency: Currency = KES, account: str = "2010") -> Line:
    return Line(account, currency, credit_minor=amount)


def month(number: int, status: FiscalPeriodStatus = OPEN, until: datetime | None = None, *, year: int = 2026) -> Period:
    [(_, first, last)] = [part for part in periods.periods_of_year(date(year, 1, 1)) if part[0] == number]
    return Period(uuid.uuid4(), number, first, last, status, until)


@pytest.mark.parametrize(
    "lines",
    [
        [],
        [debit(100)],
        [debit(100), credit(99)],
        [debit(100), debit(100)],
        [debit(0), credit(0)],
        [Line("5310", KES, 100, 100), credit(100)],
        [debit(-100), credit(-100)],
        [debit(100, USD), credit(100)],
        [debit(1)] * 101,
    ],
)
def test_an_entry_that_does_not_balance_is_refused(lines: list[Line]) -> None:
    with pytest.raises(UnbalancedEntryError):
        ledger.check_amounts_balance(lines)


@pytest.mark.parametrize(
    ("amount", "rate", "expected"),
    [
        (100, FX_RATE_SCALE, 100),
        (1, FX_RATE_SCALE // 2, 0),
        (3, FX_RATE_SCALE // 2, 2),
        (5, FX_RATE_SCALE // 2, 2),
        (1, FX_RATE_SCALE // 2 + 1, 1),
        (10_000, 12_950_000_000, 1_295_000),
    ],
)
def test_worth_is_rounded_half_to_even(amount: int, rate: int, expected: int) -> None:
    assert convert_minor(amount, rate) == expected


def test_valued_lines_balance_and_the_largest_line_takes_the_difference() -> None:
    lines = [debit(1, USD), debit(1, USD), debit(1, USD), credit(3, USD)]
    valued = ledger.value_lines(lines, {USD: FX_RATE_SCALE + FX_RATE_SCALE // 3})
    assert sum(line.functional_debit_minor for line in valued) == sum(line.functional_credit_minor for line in valued)
    assert [line.functional_minor for line in valued] == [2, 1, 1, 4]


def test_shillings_are_worth_exactly_themselves() -> None:
    lines = ledger.value_lines([debit(700), credit(700)], {KES: FX_RATE_SCALE})
    ledger.check_balanced(lines)
    wrong = [replace(line).valued(701, FX_RATE_SCALE) for line in lines]
    with pytest.raises(UnbalancedEntryError):
        ledger.check_balanced(wrong)


def test_a_contra_entry_swaps_every_line_in_place_and_undoes_itself() -> None:
    lines = ledger.value_lines([debit(10_000, USD), credit(4_000, USD), credit(6_000, USD)], {USD: 12_950_000_000})
    contra = ledger.contra_lines(lines)
    ledger.check_balanced(contra)
    for line, other in zip(lines, contra, strict=True):
        assert (other.account, other.currency, other.fx_rate_scaled) == (
            line.account,
            line.currency,
            line.fx_rate_scaled,
        )
        assert (other.debit_minor, other.credit_minor) == (line.credit_minor, line.debit_minor)
        assert (other.functional_debit_minor, other.functional_credit_minor) == (
            line.functional_credit_minor,
            line.functional_debit_minor,
        )
    assert ledger.contra_lines(contra) == lines


def test_a_year_is_twelve_whole_months_and_a_period_for_adjustments() -> None:
    parts = periods.periods_of_year(date(2027, 7, 1))
    assert [number for number, _, _ in parts] == list(range(1, 14))
    assert parts[0] == (1, date(2027, 7, 1), date(2027, 7, 31))
    assert parts[7] == (8, date(2028, 2, 1), date(2028, 2, 29))
    assert parts[11][2] == parts[12][1] == parts[12][2] == date(2028, 6, 30)
    for before, after in itertools.pairwise(parts[:12]):
        assert after[1] - before[2] == timedelta(days=1)
    with pytest.raises(ValidationError):
        periods.periods_of_year(date(2027, 7, 2))


def test_an_open_again_period_takes_entries_up_to_its_last_moment_and_not_after() -> None:
    until = periods.reopen_until(NOW, periods.DEFAULT_REOPEN_HOURS)
    assert until - NOW == timedelta(hours=48)
    period = month(2, OPEN, until)
    day = period.starts_on
    periods.check_admits(period, JournalSourceKind.POOL_DEPOSIT, day, until)
    for kind in (JournalSourceKind.POOL_DEPOSIT, JournalSourceKind.MANUAL_VOUCHER):
        with pytest.raises(PeriodClosedError):
            periods.check_admits(period, kind, day, until + MILLISECOND)


@pytest.mark.parametrize("hours", [0, -1, 73])
def test_a_period_opens_again_for_one_to_seventy_two_hours(hours: int) -> None:
    with pytest.raises(ValidationError):
        periods.reopen_until(NOW, hours)


def test_what_each_status_takes() -> None:
    for kind in JournalSourceKind:
        periods.check_admits(month(3), kind, date(2026, 3, 1), NOW)
        with pytest.raises(PeriodClosedError):
            periods.check_admits(month(3, HARD), kind, date(2026, 3, 1), NOW)
        if kind in periods.CLOSING_KINDS:
            periods.check_admits(month(3, SOFT), kind, date(2026, 3, 1), NOW)
        else:
            with pytest.raises(PeriodClosedError):
                periods.check_admits(month(3, SOFT), kind, date(2026, 3, 1), NOW)
    with pytest.raises(ValidationError, match="from 01 Mar 2026 to 31 Mar 2026"):
        periods.check_admits(month(3), JournalSourceKind.POOL_DEPOSIT, date(2026, 4, 1), NOW)


def test_money_is_counted_on_its_day_or_at_the_start_of_the_next_open_month() -> None:
    held = [month(3), month(2, SOFT), month(1, HARD), month(13)]
    assert periods.slot_for(held, date(2026, 3, 9), NOW) == Slot(held[0], date(2026, 3, 9))
    assert periods.slot_for(held, date(2026, 1, 20), NOW) == Slot(held[0], date(2026, 3, 1))
    with pytest.raises(PeriodClosedError):
        periods.slot_for([month(13)], date(2026, 12, 31), NOW)


@pytest.mark.parametrize("held", [[month(3, SOFT), month(4)], [month(1, year=2027)]])
def test_money_is_never_counted_after_today(held: list[Period]) -> None:
    for wanted in (date(2026, 3, 9), date(2026, 2, 1), date(2026, 3, 10)):
        with pytest.raises(PeriodClosedError):
            periods.slot_for(held, wanted, NOW)


def test_the_server_undoes_an_entry_of_a_closed_year_in_the_next_open_month() -> None:
    """The same day for the entry that replaces it, so a correction in January leaves last year as it was."""
    now = datetime(2027, 1, 15, 9, tzinfo=UTC)
    original = Slot(month(11, HARD), date(2026, 11, 9))
    january, february_before, adjustments = month(1, year=2027), month(2), month(13)
    held = [january, february_before, adjustments]
    assert periods.correction_slot(held, original, now) == Slot(january, date(2027, 1, 1))
    assert periods.slot_for(held, original.day, now) == Slot(january, date(2027, 1, 1))
    assert periods.contra_slot(held, original, now).period == february_before
    with pytest.raises(PeriodClosedError):
        periods.correction_slot([february_before, adjustments], original, now)


def test_the_server_undoes_an_entry_on_its_own_day_while_its_period_is_open() -> None:
    original = Slot(month(2), date(2026, 2, 14))
    assert periods.correction_slot([original.period, month(3)], original, NOW) == original


def test_undoing_an_entry_stays_in_its_period_while_that_is_open() -> None:
    original = Slot(month(2), date(2026, 2, 14))
    assert periods.contra_slot([original.period, month(3)], original, NOW) == original


@pytest.mark.parametrize(("status", "until"), [(SOFT, None), (HARD, None), (OPEN, NOW - MILLISECOND)])
def test_undoing_an_entry_of_a_closed_period_goes_to_the_earliest_open_one(
    status: FiscalPeriodStatus, until: datetime | None
) -> None:
    original = Slot(month(2, status, until), date(2026, 2, 14))
    march, april = month(3), month(4)
    assert periods.contra_slot([april, original.period, march], original, NOW) == Slot(march, date(2026, 3, 1))
    with pytest.raises(PeriodClosedError):
        periods.contra_slot([original.period, april], original, NOW)


def test_a_period_is_closed_to_daily_entries_before_it_is_closed_for_good() -> None:
    assert periods.close_to(OPEN, SOFT) == SOFT
    assert periods.close_to(SOFT, HARD) == HARD
    for status, target in ((OPEN, HARD), (HARD, SOFT), (SOFT, SOFT), (HARD, HARD)):
        with pytest.raises(InvalidTransitionError):
            periods.close_to(status, target)
    with pytest.raises(InvalidTransitionError):
        periods.check_reopenable(OPEN)


def test_every_code_in_the_chart_is_used_once_and_every_posting_has_its_account() -> None:
    codes = [account.code for account in chart.ACCOUNTS]
    assert len(codes) == len(set(codes))
    assert set(codes) >= posting.ALWAYS_NEEDED
    takes_entries = {account.code for account in chart.ACCOUNTS if account.is_posting_allowed}
    assert takes_entries >= posting.ALWAYS_NEEDED
    assert "5400" not in takes_entries
    assert set(posting.EVENT_COSTS) == set(BudgetCategory)
    assert set(posting.SUPPORT_PAID) == set(SupportKind)
    assert set(CASH_ACCOUNTS) == set(Currency)


def test_no_account_that_a_wire_is_counted_on_can_be_closed() -> None:
    for source, dest in itertools.permutations(Currency, 2):
        settlement = compute_fx_settlement(
            source=source,
            dest=dest,
            source_debited_minor=100_000,
            source_wire_fee_minor=100,
            intermediary_fee_minor=100,
            dest_receiving_fee_minor=100,
            rate_scaled=FX_RATE_SCALE,
            source_functional_rate_scaled=None if KES in (source, dest) else FX_RATE_SCALE,
        )
        assert {line.account for line in posting.exchange_lines(settlement)} <= posting.ALWAYS_NEEDED


def test_the_database_names_the_same_people_and_kinds_as_the_policy() -> None:
    assert set(row_access.OVERSIGHT) == {role.value for role in RULES[Action.FINANCE_LEDGER_VIEW].roles}
    assert set(row_access.COMMITTEE_STAFF) <= set(row_access.OVERSIGHT)
    assert set(row_access.CLOSING_KINDS) == {kind.value for kind in periods.CLOSING_KINDS}


def test_the_database_counts_an_event_record_on_the_account_the_server_chooses() -> None:
    chosen = {category.value: code for category, code in posting.EVENT_COSTS.items()}
    assert chosen == row_access.COST_ACCOUNTS | {"OTHER": row_access.OTHER_COSTS_ACCOUNT}
    assert (row_access.OTHER_COSTS_ACCOUNT, row_access.INCOME_ACCOUNT) == (
        posting.OTHER_EVENT_COSTS,
        posting.EVENT_INCOME,
    )


def test_the_trial_balance_is_exact_past_what_a_json_number_holds() -> None:
    most = 2**53 + 1
    account = ChartOfAccount(code="5810", name="Bank charges", account_type="EXPENSE", normal_balance="DEBIT")
    rows = [BalanceRow(account, "KES", most, most, most, most)] * 2
    shown = ledger_presenters.trial_balance(TrialBalance(date(2026, 1, 1), rows, leaves_out_sealed=False))
    assert json.loads(shown.model_dump_json())["rows"][0]["debit_minor"] == "9007199254740993"
    assert shown.functional_debit_minor == shown.functional_credit_minor == "18014398509481986"
