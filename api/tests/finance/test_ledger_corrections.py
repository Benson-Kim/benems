"""Where an event record is counted after any order of corrections, closed months and months that are opened again."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import accumulate, groupby

import pytest
from django.utils import timezone

from apps.finance.domain.errors import PeriodClosedError
from apps.finance.domain.rules import local_day
from apps.finance.models import FinancialRecord, FiscalPeriod, JournalBatch, JournalLine
from apps.finance.services import fiscal_periods, records
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.finance.support import REASON, Treasury, at, fresh

pytestmark = pytest.mark.django_db

OLD, NEW = "the year before", "this year"


@dataclass
class Books:
    """One record, and the last two months of one fiscal year with the first two of the next. Today is in the last."""

    treasury: Treasury
    months: list[FiscalPeriod]
    row: FinancialRecord
    had: set[int] = field(default_factory=set)

    def day(self, month: int, later: int = 0) -> date:
        """The first day of a month, or one of the days after it that is not after today."""
        return min(self.months[month].starts_on + timedelta(days=later), local_day(timezone.now()))

    def year_of(self, day: date) -> str:
        return OLD if day < self.months[2].starts_on else NEW

    def entries(self) -> list[tuple[date, int]]:
        """What each entry adds to the costs, by its day."""
        with rls_transaction(SYSTEM_CONTEXT):
            batches = JournalBatch.objects.filter(source_financial_record=self.row)
            batches |= JournalBatch.objects.filter(origin_batch__source_financial_record=self.row)
            batches |= JournalBatch.objects.filter(reverses_batch__in=batches.values("pk"))
            lines = JournalLine.objects.filter(account__code="5310", batch__in=batches.values("pk"))
            lines = lines.select_related("batch")
            return sorted((line.batch.accounting_date, line.debit_minor - line.credit_minor) for line in lines)

    def totals(self) -> dict[str, int]:
        found = {OLD: 0, NEW: 0}
        for day, amount in self.entries():
            found[self.year_of(day)] += amount
        return found

    def statuses(self) -> list[bool]:
        """Which of the months take entries."""
        with rls_transaction(SYSTEM_CONTEXT):
            found = dict(FiscalPeriod.objects.values_list("pk", "status"))
        return [found[month.pk] == "OPEN" for month in self.months]

    # --- Steps ------------------------------------------------------------------------------------

    def correct(self, **changes: object) -> None:
        version = at(fresh(self.row).version)
        records.update_record(self.treasury.budgeter, self.row.pk, changes, expected=version, now=timezone.now())
        self.had.add(fresh(self.row).amount_minor)

    def archive(self) -> None:
        version = at(fresh(self.row).version)
        records.archive_record(self.treasury.budgeter, self.row.pk, REASON, expected=version, now=timezone.now())

    def restore(self) -> None:
        version = at(fresh(self.row).version)
        records.restore_record(self.treasury.budgeter, self.row.pk, expected=version, now=timezone.now())

    def close(self, *months: int) -> None:
        for month in months:
            period = fresh(self.months[month])
            fiscal_periods.soft_close(self.treasury.keeper, period.pk, expected=at(period.version), now=timezone.now())

    def reopen(self, month: int) -> None:
        now = timezone.now()
        asked = fiscal_periods.request_reopen(
            self.treasury.keeper, self.months[month].pk, reason=REASON, hours=4, now=now
        )
        fiscal_periods.approve_reopen(self.treasury.second, asked.pk, expected=at(asked.version), now=now)

    def check(self) -> None:
        """At the end of every day the record counts for nothing, or for one amount that it had. So no year holds it
        twice, and none takes back more than the years before it still hold."""
        entries, row = self.entries(), fresh(self.row)
        by_day = [sum(amount for _, amount in found) for _, found in groupby(entries, key=lambda one: one[0])]
        assert set(accumulate(by_day)) <= {0, *self.had}, entries
        assert sum(by_day) == (0 if row.archived_at else row.amount_minor)


@pytest.fixture
def books(treasury: Treasury) -> Books:
    this_month = local_day(timezone.now()).replace(day=1)
    first = (this_month - timedelta(days=1)).replace(day=1)
    fiscal_periods.create_year(
        treasury.keeper, name="Before", starts_on=first.replace(year=first.year - 1), now=timezone.now()
    )
    with rls_transaction(SYSTEM_CONTEXT):
        rows = FiscalPeriod.objects.exclude(number=13).filter(starts_on__lte=this_month).order_by("-starts_on")[:4]
        months = list(rows)[::-1]
    row = treasury.record(amount_minor=100, occurred_on=months[0].starts_on + timedelta(days=9))
    return Books(treasury, months, row, {100})


# --- One order at a time --------------------------------------------------------------------------


def test_a_restored_record_is_never_counted_before_its_archiving_was(books: Books) -> None:
    books.close(0, 1)
    books.archive()
    assert books.totals() == {OLD: 100, NEW: -100}
    books.reopen(0)
    books.restore()
    books.check()
    assert books.totals() == {OLD: 100, NEW: 0}


def test_a_day_corrected_from_a_closed_month_stays_where_it_is_counted(books: Books) -> None:
    books.correct(occurred_on=books.day(1, 1))
    books.close(0, 1)
    books.reopen(0)
    books.correct(occurred_on=books.day(0, 27))
    books.check()
    assert books.totals() == {OLD: 100, NEW: 0}


def test_a_day_corrected_to_a_closed_month_stays_where_it_is_counted(books: Books) -> None:
    books.close(1)
    books.correct(occurred_on=books.day(1, 1))
    books.check()
    assert books.totals() == {OLD: 100, NEW: 0}


def test_a_day_corrected_after_the_amount_was_corrected_later_counts_once(books: Books) -> None:
    books.close(0, 1)
    books.correct(amount_minor=120)
    books.reopen(0)
    books.correct(occurred_on=books.day(0, 10))
    books.check()
    assert books.totals() == {OLD: 100, NEW: 20}


@pytest.mark.parametrize("through_another_day", [True, False])
def test_a_day_that_stayed_behind_can_be_moved_once_both_months_are_open(
    books: Books, through_another_day: bool
) -> None:
    corrected, first = books.day(1, 1), books.day(0, 9)
    books.close(1)
    books.correct(occurred_on=corrected)
    books.reopen(1)
    books.correct(occurred_on=corrected)
    assert books.entries() == [(first, 100)]
    if through_another_day:
        books.correct(occurred_on=books.day(1, 2))
        books.correct(occurred_on=corrected)
    else:
        books.archive()
        books.restore()
    books.check()
    assert books.entries()[0][0] == first
    assert sum(amount for day, amount in books.entries() if day == corrected) == 100


def test_a_corrected_day_is_counted_on_that_day_while_both_months_are_open(books: Books) -> None:
    books.close(0, 1)
    books.reopen(0)
    books.reopen(1)
    books.correct(occurred_on=books.day(1, 1))
    books.check()
    assert books.entries()[-1] == (books.day(1, 1), 100)
    books.correct(occurred_on=books.day(2))
    books.check()
    assert books.totals() == {OLD: 0, NEW: 100}


# --- Any order ------------------------------------------------------------------------------------


# Each of these orders counts a record twice, or takes back too much, when a corrected day always moves an entry.
ORDERS = (2, 4, 5, 6, 9, 29, 31, 101, 108, 119)
STEPS = 6


def _one_step(books: Books, are_open: list[bool], chance: random.Random) -> None:
    kind = chance.choice(["day", "day", "amount", "archive", "month", "month", "month"])
    closed = [month for month in range(4) if not are_open[month]]
    row = fresh(books.row)
    if kind == "month" and closed and chance.random() < 0.5:
        books.reopen(chance.choice(closed))
    elif kind == "month":
        counted_in = [month for month in (0, 1, 2) if books.months[month].facts().covers(row.occurred_on)]
        # Never the month of today, because hardly anything can be recorded while that is closed.
        books.close(*{chance.choice([*counted_in, 0, 1, 2])}.difference(closed))
    elif row.archived_at is not None:
        books.restore()
    elif kind == "archive":
        books.archive()
    elif kind == "amount":
        books.correct(amount_minor=chance.randrange(1, 10) * 100)
    else:
        day, before = books.day(chance.randrange(4), chance.randrange(28)), books.totals()
        books.correct(occurred_on=day)
        year = books.year_of(day)
        if year == books.year_of(row.occurred_on):
            assert books.totals()[year] >= before[year], "a day corrected within a year took the expense out of it"


def walk(books: Books, seed: int) -> None:
    """Another record, of either year, through some steps in an order of their own."""
    chance = random.Random(seed)  # noqa: S311 (chooses test steps)
    for month, is_open in enumerate(books.statuses()):
        if not is_open:
            books.reopen(month)
    day = books.day(seed % 3, 9)
    order = Books(books.treasury, books.months, books.treasury.record(amount_minor=100, occurred_on=day), {100})
    after, is_open_now = order.entries(), order.statuses()
    for _ in range(STEPS):
        before, was_open = after, is_open_now
        refused = False
        try:
            _one_step(order, was_open, chance)
        except PeriodClosedError:
            refused = True
        order.check()
        after, is_open_now = order.entries(), order.statuses()
        assert not refused or after == before
        for period, stays_open in zip(order.months, was_open, strict=True):
            if not stays_open:
                facts = period.facts()
                assert [one for one in after if facts.covers(one[0])] == [one for one in before if facts.covers(one[0])]


def test_a_record_counts_once_whatever_happens_to_it_and_to_the_months(books: Books) -> None:
    for seed in ORDERS:
        walk(books, seed)
