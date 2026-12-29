"""Money recorded in the fund pools and on events, and how the general ledger counts it."""

from __future__ import annotations

import uuid
from datetime import date
from io import StringIO
from json import loads

import pytest
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from apps.finance.adapters import FunctionalCurrencyOnly, register_rate_source
from apps.finance.domain.enums import BudgetCategory, RecordKind, SupportKind
from apps.finance.domain.errors import PeriodClosedError, RateMissingError
from apps.finance.models import ChartOfAccount, FinancialRecord, FiscalPeriod, FundMovement, JournalBatch, JournalLine
from apps.finance.services import budget_lines, chart, fiscal_periods, records
from apps.platform.domain.errors import ConflictError
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.finance.support import REASON, Treasury, a_student, at, balance_matches, count, fresh, new_pool, new_student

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


# --- Closed periods -------------------------------------------------------------------------------


def period_of(day: date) -> FiscalPeriod:
    with rls_transaction(SYSTEM_CONTEXT):
        return FiscalPeriod.objects.exclude(number=13).get(starts_on__lte=day, ends_on__gte=day)


def close(treasury: Treasury, period: FiscalPeriod) -> None:
    fiscal_periods.soft_close(treasury.keeper, period.pk, expected=at(fresh(period).version), now=timezone.now())


def test_a_late_correction_is_counted_in_the_next_open_month(treasury: Treasury) -> None:
    """What was reported for a closed month stays as it was."""
    row = treasury.record()
    month = period_of(row.occurred_on)
    with rls_transaction(SYSTEM_CONTEXT):
        following = FiscalPeriod.objects.filter(starts_on__gt=month.ends_on).order_by("starts_on").first()
    assert following is not None
    close(treasury, month)
    edit(treasury, row.pk, amount_minor=700)
    with rls_transaction(SYSTEM_CONTEXT):
        entries = list(JournalBatch.objects.order_by(*AS_POSTED).values_list("source_kind", "accounting_date"))
    assert entries[0] == ("EVENT_RECORD", row.occurred_on)
    others = [day for _, day in entries[1:]]
    # An earlier month of the test year may be open still, and undoing an entry takes the earliest.
    assert all(period_of(day).pk != month.pk for day in others)
    assert entries[2] == ("EVENT_RECORD", following.starts_on)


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


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_older_money_is_counted_once_in_the_name_of_whoever_recorded_it(treasury: Treasury) -> None:
    treasury.paid()
    row = treasury.record()
    before = sorted(posted())
    forget_every_entry()
    assert posted() == []

    def run() -> dict[str, int]:
        out = StringIO()
        call_command("kh_post_ledger_history", stdout=out)
        found: dict[str, int] = loads(out.getvalue())
        return found

    assert run() == {"movements": 2, "records": 1, "refused": 0}
    assert sorted(posted()) == before
    with rls_transaction(SYSTEM_CONTEXT):
        assert JournalBatch.objects.get(source_financial_record=row).posted_by_id == treasury.budgeter.pk
    assert run() == {"movements": 0, "records": 0, "refused": 0}
    assert sorted(posted()) == before


def forget_every_entry() -> None:
    """Leaves the money as a database had it before the ledger."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("RESET ROLE")
        for model in (JournalLine, JournalBatch):
            table = model._meta.db_table
            cursor.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
            model.objects.all()._raw_delete("default")
            cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")
            cursor.execute(f"ALTER TABLE {table} DISABLE TRIGGER {table}_no_truncate")
