"""Ledger rules that must hold when requests arrive together."""

from __future__ import annotations

import uuid
from functools import partial

import pytest
from django.db import connection, transaction
from django.utils import timezone

from apps.finance.domain.ledger import LedgerCurrency
from apps.finance.domain.rules import local_day
from apps.finance.models import (
    ChartOfAccount,
    FinancialRecord,
    FiscalPeriod,
    FundMovement,
    JournalBatch,
    JournalLine,
    ManualJournalVoucher,
)
from apps.finance.services import budget_lines, chart, fiscal_periods, vouchers
from apps.finance.services.context import writing
from apps.finance.services.history import post_history
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.locks import lock_subject
from tests.finance.support import REASON, Treasury, at, balance_matches, count, forget_every_entry, fresh, new_treasury
from tests.scholarships.support import run_together

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]


@pytest.fixture
def treasury(transactional_db: None) -> Treasury:
    return new_treasury()


def this_month() -> FiscalPeriod:
    today = local_day(timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        return FiscalPeriod.objects.exclude(number=13).get(starts_on__lte=today, ends_on__gte=today)


def submitted(treasury: Treasury) -> ManualJournalVoucher:
    period = this_month()
    with rls_transaction(SYSTEM_CONTEXT):
        ids = dict(ChartOfAccount.objects.filter(code__in=["5810", "2010"]).values_list("code", "pk"))
    details = vouchers.VoucherDetails(
        "Bank fees",
        period.pk,
        period.starts_on,
        [
            vouchers.DraftLine(ids["5810"], LedgerCurrency.KES, 900, 0),
            vouchers.DraftLine(ids["2010"], LedgerCurrency.KES, 0, 900),
        ],
    )
    row = vouchers.create_voucher(treasury.keeper, details, now=timezone.now())
    return vouchers.submit_voucher(treasury.keeper, row.pk, expected=at(row.version), now=timezone.now())


def test_people_approving_one_voucher_together_post_it_once(treasury: Treasury) -> None:
    row = submitted(treasury)
    outcomes = run_together(
        [
            partial(vouchers.approve_voucher, by, row.pk, expected=at(row.version), now=timezone.now())
            for by in (treasury.second, treasury.third) * 4
        ]
    )
    assert outcomes.count("ok") == 1, outcomes
    assert set(outcomes) <= {"ok", "InvalidTransitionError", "PreconditionFailedError"}, outcomes
    assert count(JournalBatch) == 1
    assert verify_audit_chain()[1] is None


def test_an_entry_is_asked_to_be_undone_once(treasury: Treasury) -> None:
    row = submitted(treasury)
    vouchers.approve_voucher(treasury.second, row.pk, expected=at(row.version), now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        batch = JournalBatch.objects.get()
    outcomes = run_together(
        [
            partial(vouchers.request_reversal, by, batch.pk, REASON, now=timezone.now())
            for by in (treasury.keeper, treasury.second, treasury.third) * 2
        ]
    )
    assert outcomes.count("ok") == 1, outcomes
    assert outcomes.count("ConflictError") == 5, outcomes


def test_no_deposit_lands_in_a_month_that_closes_at_that_moment(treasury: Treasury) -> None:
    period = this_month()
    outcomes = run_together(
        [partial(treasury.fund, 1_000)] * 6
        + [
            partial(
                fiscal_periods.soft_close, treasury.keeper, period.pk, expected=at(period.version), now=timezone.now()
            )
        ]
    )
    assert outcomes[-1] == "ok", outcomes
    assert set(outcomes) <= {"ok", "PeriodClosedError"}, outcomes
    kept = outcomes[:-1].count("ok")
    assert balance_matches(treasury.pool) == 1_000 * kept
    assert count(JournalBatch) == count(FundMovement) == kept
    assert fresh(period).status == "SOFT_CLOSE"
    assert run_together([partial(treasury.fund, 1_000)]) == ["PeriodClosedError"]


def test_payments_added_while_their_line_changes_category_end_on_its_account(treasury: Treasury) -> None:
    line = treasury.line()
    outcomes = run_together(
        [partial(treasury.record, budget_line_id=line.pk) for _ in range(5)]
        + [
            partial(
                budget_lines.update_line,
                treasury.budgeter,
                line.pk,
                {"category": "TRAVEL"},
                expected=at(line.version),
                now=timezone.now(),
            )
        ]
    )
    assert outcomes == ["ok"] * 6, outcomes
    totals = {"5210": 0, "5220": 0}
    with rls_transaction(SYSTEM_CONTEXT):
        for one in JournalLine.objects.filter(account__code__in=totals).select_related("account"):
            totals[one.account.code] += one.debit_minor - one.credit_minor
    assert totals == {"5210": 100_000, "5220": 0}


def test_an_account_that_closes_while_a_voucher_is_approved_gives_a_refusal(treasury: Treasury) -> None:
    row = submitted(treasury)
    with rls_transaction(SYSTEM_CONTEXT):
        account = ChartOfAccount.objects.get(code="5810")
    outcomes = run_together(
        [
            partial(vouchers.approve_voucher, treasury.second, row.pk, expected=at(row.version), now=timezone.now()),
            partial(
                chart.update_account,
                treasury.keeper,
                account.pk,
                {"is_posting_allowed": False},
                expected=at(account.version),
                now=timezone.now(),
            ),
        ]
    )
    assert outcomes in (["ok", "ok"], ["ConflictError", "ok"]), outcomes
    assert count(JournalBatch) == outcomes[:1].count("ok")


def test_a_person_a_write_is_about_is_held_until_it_commits(treasury: Treasury) -> None:
    held, free = uuid.uuid4(), uuid.uuid4()

    def erase(person: uuid.UUID) -> None:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '300ms'")
            lock_subject("beneficiary", person)

    with writing(treasury.keeper, timezone.now(), subjects=lambda: [("beneficiary", held)]):
        assert run_together([partial(erase, held), partial(erase, free)]) == ["OperationalError", "ok"]
    assert run_together([partial(erase, held)]) == ["ok"]


def test_older_money_is_counted_once_by_two_runs_at_once(treasury: Treasury) -> None:
    for _ in range(4):
        treasury.fund(1_000)
        treasury.record()
    with transaction.atomic():
        forget_every_entry()
    outcomes = run_together([post_history] * 2)
    assert outcomes == ["ok", "ok"], outcomes
    assert count(JournalBatch) == 8


def test_older_money_that_somebody_is_changing_is_left_and_reported(treasury: Treasury) -> None:
    held, free = treasury.record(), treasury.record()
    with transaction.atomic():
        forget_every_entry()
    reports = []

    def run() -> None:
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '300ms'")
        reports.append(post_history().facts())

    with rls_transaction(SYSTEM_CONTEXT):
        FinancialRecord.objects.select_for_update().get(pk=held.pk)
        assert run_together([run]) == ["ok"]
    assert reports == [{"movements": 0, "records": 1, "dated_later": 0, "refused": {"in_use": 1}}]
    with rls_transaction(SYSTEM_CONTEXT):
        assert JournalBatch.objects.get().source_financial_record_id == free.pk


def test_two_overlapping_years_are_never_both_added(treasury: Treasury) -> None:
    outcomes = run_together(
        [
            partial(
                fiscal_periods.create_year,
                treasury.keeper,
                name=f"Year {month}",
                starts_on=this_month().starts_on.replace(year=2060, month=month),
                now=timezone.now(),
            )
            for month in (1, 4, 7, 10)
        ]
    )
    assert outcomes.count("ok") == 1, outcomes
    assert outcomes.count("ConflictError") == 3, outcomes
