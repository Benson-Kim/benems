"""Money recorded in the fund pools and on events, and how the general ledger counts it."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from io import StringIO
from json import loads
from typing import Any

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.finance.adapters import FunctionalCurrencyOnly, register_rate_source
from apps.finance.domain.enums import BudgetCategory, RecordKind, SupportKind
from apps.finance.domain.errors import PeriodClosedError, RateMissingError
from apps.finance.domain.fx import FX_RATE_SCALE
from apps.finance.domain.rules import local_day
from apps.finance.models import (
    ChartOfAccount,
    EventBudgetLine,
    FinancialRecord,
    FiscalPeriod,
    FundMovement,
    JournalBatch,
    JournalLine,
)
from apps.finance.services import budget_lines, chart, fiscal_periods, history, journal, records
from apps.platform.domain.errors import ConflictError
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.finance.support import (
    REASON,
    Treasury,
    a_student,
    at,
    balance_matches,
    count,
    forget_every_entry,
    fresh,
    new_pool,
    new_student,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
Posted = tuple[str, list[tuple[str, int, int]]]


# A correction posts both its entries at one moment: the undoing first.
AS_POSTED = ("posted_at", "-source_kind")


def posted() -> list[Posted]:
    """Every entry in the order it was posted: its kind, and the account, debit and credit of each line."""
    with rls_transaction(SYSTEM_CONTEXT):
        return [
            (
                batch.source_kind,
                [
                    (line.account.code, line.debit_minor, line.credit_minor)
                    for line in batch.lines.select_related("account").order_by("position")
                ],
            )
            for batch in JournalBatch.objects.order_by(*AS_POSTED)
        ]


def standing_total() -> dict[str, int]:
    """Debits less credits by account, over every entry."""
    totals: dict[str, int] = {}
    with rls_transaction(SYSTEM_CONTEXT):
        for line in JournalLine.objects.select_related("account"):
            change = line.functional_debit_minor - line.functional_credit_minor
            totals[line.account.code] = totals.get(line.account.code, 0) + change
    assert sum(totals.values()) == 0
    return {code: amount for code, amount in totals.items() if amount}


def test_a_deposit_and_a_withdrawal_reach_the_bank_account(treasury: Treasury) -> None:
    treasury.fund(90_000)
    treasury.execute(treasury.granted(60_000))
    assert posted() == [
        ("POOL_DEPOSIT", [("1020-KES", 90_000, 0), ("4010", 0, 90_000)]),
        ("POOL_WITHDRAWAL", [("5820", 60_000, 0), ("1020-KES", 0, 60_000)]),
    ]
    assert standing_total()["1020-KES"] == fresh(treasury.pool).balance_minor


@pytest.mark.parametrize(("support", "account"), [(SupportKind.SCHOLARSHIP, "5110"), (SupportKind.SUPPORT, "5120")])
def test_a_paid_allocation_is_counted_once_by_what_it_paid_for(
    treasury: Treasury, support: SupportKind, account: str
) -> None:
    row = treasury.paid(a_student(new_student()), support_kind=support)
    assert posted()[-1] == (
        "ALLOCATION_DISBURSEMENT",
        [(account, row.amount_minor, 0), ("1020-KES", 0, row.amount_minor)],
    )
    with rls_transaction(SYSTEM_CONTEXT):
        [leg] = FundMovement.objects.filter(allocation=row, journal_batch__isnull=False)
        assert leg.fund_pool_id == treasury.pool.pk
        [batch] = JournalBatch.objects.filter(source_movement=leg)
    assert "Zawadi" not in batch.description
    assert batch.posted_by_id == treasury.keeper.pk


def test_dollars_are_counted_in_dollars_and_in_shillings(treasury: Treasury) -> None:
    pool = new_pool(treasury.keeper, Currency.USD)
    treasury.fund(10_001, pool)
    with rls_transaction(SYSTEM_CONTEXT):
        lines = list(JournalLine.objects.select_related("account").order_by("position"))
    assert [(line.account.code, line.currency, line.facts().amount_minor) for line in lines] == [
        ("1010-USD", "USD", 10_001),
        ("4010", "USD", 10_001),
    ]
    assert {line.facts().functional_minor for line in lines} == {1_295_130}


@pytest.mark.parametrize(
    ("currency", "bank", "worth"), [(Currency.EUR, "1015-EUR", 7_000_000), (Currency.GBP, "1016-GBP", 8_250_000)]
)
def test_a_scholarship_is_paid_in_euros_or_pounds(
    treasury: Treasury, currency: Currency, bank: str, worth: int
) -> None:
    pool = new_pool(treasury.keeper, currency)
    treasury.fund(50_000, pool)
    row = treasury.approved(
        a_student(new_student()), amount=50_000, currency=currency, support_kind=SupportKind.SCHOLARSHIP
    )
    treasury.pay(row, pool=pool)
    assert posted()[-1] == ("ALLOCATION_DISBURSEMENT", [("5110", 50_000, 0), (bank, 0, 50_000)])
    assert standing_total() == {"4010": -worth, "5110": worth}
    assert balance_matches(pool) == 0


def test_dollars_without_a_rate_are_refused_and_nothing_is_kept(treasury: Treasury) -> None:
    pool = new_pool(treasury.keeper, Currency.USD)
    before = register_rate_source(FunctionalCurrencyOnly())
    try:
        with pytest.raises(RateMissingError):
            treasury.fund(10_000, pool)
    finally:
        register_rate_source(before)
    assert fresh(pool).balance_minor == 0
    assert (count(FundMovement), count(JournalBatch)) == (0, 0)


@pytest.mark.parametrize(
    ("category", "account"), [(BudgetCategory.TRAVEL, "5210"), (BudgetCategory.MEALS, "5220"), (None, "5310")]
)
def test_an_event_expense_is_owed_under_what_it_was_for(
    treasury: Treasury, category: BudgetCategory | None, account: str
) -> None:
    line_id = None
    if category is not None:
        line_id = budget_lines.create_line(
            treasury.budgeter,
            treasury.event.pk,
            category=category,
            description="Planned",
            currency=Currency.KES,
            planned_minor=1_000,
            now=timezone.now(),
        ).pk
    row = treasury.record(budget_line_id=line_id)
    assert posted() == [("EVENT_RECORD", [(account, row.amount_minor, 0), ("2010", 0, row.amount_minor)])]


def test_event_income_is_due_to_the_organization(treasury: Treasury) -> None:
    row = treasury.record(kind=RecordKind.INCOME)
    assert posted() == [("EVENT_RECORD", [("1250", row.amount_minor, 0), ("4190", 0, row.amount_minor)])]


def edit(treasury: Treasury, row_id: uuid.UUID, **changes: object) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        version = FinancialRecord.objects.get(pk=row_id).version
    records.update_record(treasury.budgeter, row_id, changes, expected=at(version), now=timezone.now())


def test_a_corrected_record_undoes_its_entry_and_posts_another(treasury: Treasury) -> None:
    row = treasury.record()
    first = row.amount_minor
    edit(treasury, row.pk, amount_minor=700)
    edit(treasury, row.pk, amount_minor=800)
    assert [kind for kind, _ in posted()] == [
        "EVENT_RECORD",
        "REVERSAL",
        "EVENT_RECORD",
        "REVERSAL",
        "EVENT_RECORD",
    ]
    assert posted()[1] == ("REVERSAL", [("5310", 0, first), ("2010", first, 0)])
    assert standing_total() == {"5310": 800, "2010": -800}


def test_a_change_of_words_posts_nothing(treasury: Treasury) -> None:
    row = treasury.record()
    edit(treasury, row.pk, description="Lunch for forty volunteers")
    edit(treasury, row.pk, amount_minor=row.amount_minor)
    assert len(posted()) == 1


def test_an_archived_record_counts_for_nothing_until_it_is_restored(treasury: Treasury) -> None:
    row = treasury.record()
    records.archive_record(treasury.budgeter, row.pk, REASON, expected=at(fresh(row).version), now=timezone.now())
    assert standing_total() == {}
    records.restore_record(treasury.budgeter, row.pk, expected=at(fresh(row).version), now=timezone.now())
    assert standing_total() == {"5310": row.amount_minor, "2010": -row.amount_minor}


def recategorize(treasury: Treasury, line_id: uuid.UUID, **changes: object) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        version = EventBudgetLine.objects.get(pk=line_id).version
    budget_lines.update_line(treasury.budgeter, line_id, changes, expected=at(version), now=timezone.now())


def test_payments_follow_their_budget_line_to_another_category(treasury: Treasury) -> None:
    line = treasury.line()
    kept, archived = (treasury.record(budget_line_id=line.pk, amount_minor=amount) for amount in (700, 900))
    treasury.record(budget_line_id=line.pk, amount_minor=300)
    records.archive_record(treasury.budgeter, archived.pk, REASON, expected=at(1), now=timezone.now())
    assert standing_total() == {"5220": 1_000, "2010": -1_000}
    recategorize(treasury, line.pk, category="TRAVEL")
    assert standing_total() == {"5210": 1_000, "2010": -1_000}
    assert fresh(kept).version == 1
    before = len(posted())
    recategorize(treasury, line.pk, category="ACCOMMODATION", planned_minor=1)
    assert len(posted()) == before


def test_a_corrected_payment_keeps_the_exchange_rate_of_its_day(treasury: Treasury) -> None:
    line = treasury.line(currency=Currency.USD)
    row = treasury.record(budget_line_id=line.pk, currency=Currency.USD, amount_minor=1_000)
    assert standing_total()["2010"] == -129_500

    class Doubled:
        def rate(self, currency: Currency, day: date) -> int | None:
            return 259 * FX_RATE_SCALE if currency == Currency.USD else FX_RATE_SCALE

    register_rate_source(Doubled())
    recategorize(treasury, line.pk, category="TRAVEL")
    assert standing_total() == {"5210": 129_500, "2010": -129_500}
    edit(treasury, row.pk, amount_minor=2_000)
    assert standing_total() == {"5210": 259_000, "2010": -259_000}


def test_a_line_with_too_many_payments_keeps_its_category(treasury: Treasury, monkeypatch: pytest.MonkeyPatch) -> None:
    line = treasury.line()
    for _ in range(2):
        treasury.record(budget_line_id=line.pk)
    monkeypatch.setattr(journal, "MAX_MOVED_PAYMENTS", 1)
    with pytest.raises(ConflictError, match="move payments to it until 1 are left, then change this one"):
        recategorize(treasury, line.pk, category="TRAVEL")
    assert (fresh(line).category, fresh(line).version) == ("MEALS", line.version)
    assert count(JournalBatch) == 2
    assert set(standing_total()) == {"5220", "2010"}
    recategorize(treasury, line.pk, category="VENUE")
    assert (fresh(line).category, count(JournalBatch)) == ("VENUE", 2)


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_a_payment_from_before_the_ledger_is_counted_when_its_line_changes(treasury: Treasury) -> None:
    line = treasury.line()
    treasury.record(budget_line_id=line.pk, amount_minor=700)
    forget_every_entry()
    recategorize(treasury, line.pk, category="VENUE")
    assert standing_total() == {"5220": 700, "2010": -700}


# --- Closed periods -------------------------------------------------------------------------------


def period_of(day: date) -> FiscalPeriod:
    with rls_transaction(SYSTEM_CONTEXT):
        return FiscalPeriod.objects.exclude(number=13).get(starts_on__lte=day, ends_on__gte=day)


def close(treasury: Treasury, period: FiscalPeriod) -> None:
    fiscal_periods.soft_close(treasury.keeper, period.pk, expected=at(fresh(period).version), now=timezone.now())


def start_of_month() -> date:
    return local_day(timezone.now()).replace(day=1)


def dated() -> list[tuple[str, date]]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(JournalBatch.objects.order_by(*AS_POSTED).values_list("source_kind", "accounting_date"))


def test_a_late_correction_is_counted_in_the_next_open_month(treasury: Treasury) -> None:
    """What was reported for a closed month stays as it was."""
    row = treasury.record(occurred_on=start_of_month() - timedelta(days=1))
    close(treasury, period_of(row.occurred_on))
    edit(treasury, row.pk, amount_minor=700)
    assert dated() == [
        ("EVENT_RECORD", row.occurred_on),
        ("REVERSAL", start_of_month()),
        ("EVENT_RECORD", start_of_month()),
    ]


@pytest.mark.parametrize("is_archived", [False, True])
def test_a_correction_never_moves_an_expense_between_years(treasury: Treasury, is_archived: bool) -> None:
    """The usual state after a year ends: its months are closed, one of them is open again for some hours, and the
    period for adjustments still takes entries. Undoing in either would take the expense out of that year."""
    first_open = (start_of_month() - timedelta(days=1)).replace(day=1)
    year = fiscal_periods.create_year(
        treasury.keeper,
        name="The year before",
        starts_on=first_open.replace(year=first_open.year - 1),
        now=timezone.now(),
    )
    row = treasury.record(occurred_on=first_open - timedelta(days=10))
    with rls_transaction(SYSTEM_CONTEXT):
        months = list(FiscalPeriod.objects.filter(fiscal_year=year, number__range=(2, 12)))
    for month in months:
        close(treasury, month)
    if is_archived:
        records.archive_record(treasury.budgeter, row.pk, REASON, expected=at(row.version), now=timezone.now())
    else:
        edit(treasury, row.pk, amount_minor=700)
    later = [("REVERSAL", first_open), ("EVENT_RECORD", first_open)]
    assert dated() == [("EVENT_RECORD", row.occurred_on), *later[: 1 if is_archived else 2]]


def test_a_corrected_record_stays_where_it_is_counted_when_an_older_month_opens(treasury: Treasury) -> None:
    row = treasury.record(occurred_on=start_of_month() - timedelta(days=1))
    month = period_of(row.occurred_on)
    close(treasury, month)
    edit(treasury, row.pk, amount_minor=700)
    asked = fiscal_periods.request_reopen(treasury.keeper, month.pk, reason=REASON, hours=4, now=timezone.now())
    fiscal_periods.approve_reopen(treasury.second, asked.pk, expected=at(asked.version), now=timezone.now())
    edit(treasury, row.pk, amount_minor=800)
    assert dated()[-2:] == [("REVERSAL", start_of_month()), ("EVENT_RECORD", start_of_month())]


def test_no_money_is_recorded_while_today_is_in_a_closed_month(treasury: Treasury) -> None:
    """Counted next month, it would be missing from every report up to today."""
    close(treasury, period_of(local_day(timezone.now())))
    with pytest.raises(PeriodClosedError):
        treasury.fund(1_000)
    assert fresh(treasury.pool).balance_minor == 0


def test_no_money_is_recorded_while_every_period_is_closed(treasury: Treasury) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        every = list(FiscalPeriod.objects.all())
    for period in every:
        close(treasury, period)
    with pytest.raises(PeriodClosedError):
        treasury.fund(1_000)
    assert fresh(treasury.pool).balance_minor == 0


def test_an_account_money_is_counted_on_stays_open(treasury: Treasury) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        rows = {row.code: row for row in ChartOfAccount.objects.filter(code__in=["1020-KES", "5910"])}
    for code, allowed in (("1020-KES", False), ("5910", True)):
        row = rows[code]
        change = {"is_posting_allowed": False}
        if allowed:
            changed = chart.update_account(
                treasury.keeper, row.pk, change, expected=at(row.version), now=timezone.now()
            )
            assert not changed.is_posting_allowed
        else:
            with pytest.raises(ConflictError):
                chart.update_account(treasury.keeper, row.pk, change, expected=at(row.version), now=timezone.now())


# --- Money recorded before the ledger -------------------------------------------------------------


def post_history() -> dict[str, Any]:
    out = StringIO()
    call_command("kh_post_ledger_history", stdout=out)
    found: dict[str, Any] = loads(out.getvalue())
    return found


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_older_money_is_counted_once_in_the_name_of_whoever_recorded_it(treasury: Treasury) -> None:
    treasury.paid()
    row = treasury.record()
    before = sorted(posted())
    forget_every_entry()
    assert posted() == []

    assert post_history() == {"movements": 2, "records": 1, "dated_later": 0, "refused": {}}
    assert sorted(posted()) == before
    with rls_transaction(SYSTEM_CONTEXT):
        assert JournalBatch.objects.get(source_financial_record=row).posted_by_id == treasury.budgeter.pk
    assert post_history() == {"movements": 0, "records": 0, "dated_later": 0, "refused": {}}
    assert sorted(posted()) == before


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_older_money_reports_what_was_dated_later_and_why_some_was_left(treasury: Treasury) -> None:
    old = treasury.record(occurred_on=start_of_month() - timedelta(days=1))
    treasury.record(currency=Currency.USD)
    forget_every_entry()
    close(treasury, period_of(old.occurred_on))
    register_rate_source(FunctionalCurrencyOnly())
    assert post_history() == {
        "movements": 0,
        "records": 1,
        "dated_later": 1,
        "refused": {"exchange_rate_missing": 1},
    }
    assert dated() == [("EVENT_RECORD", start_of_month())]


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_older_money_goes_on_when_a_month_runs_out_during_the_run(treasury: Treasury) -> None:
    day = start_of_month() - timedelta(days=1)
    for _ in range(2):
        treasury.record(occurred_on=day)
    forget_every_entry()
    month = period_of(day)
    close(treasury, month)
    asked = fiscal_periods.request_reopen(treasury.keeper, month.pk, reason=REASON, hours=4, now=timezone.now())
    fiscal_periods.approve_reopen(treasury.second, asked.pk, expected=at(asked.version), now=timezone.now())
    now = timezone.now()
    times = iter([now, now + timedelta(hours=5)])
    report = history.post_history(clock=lambda: next(times))
    assert report.facts() == {"movements": 0, "records": 2, "dated_later": 1, "refused": {}}
    assert dated() == [("EVENT_RECORD", day), ("EVENT_RECORD", start_of_month())]
