"""What the database itself refuses in the general ledger, whichever code asks."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, timedelta
from functools import partial
from typing import Any

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models import Model
from django.utils import timezone

from apps.finance.db.row_access import CHECKS
from apps.finance.domain.fx import FX_RATE_SCALE, Basis
from apps.finance.domain.rules import local_day
from apps.finance.models import (
    ChartOfAccount,
    EventBudgetLine,
    FinancialRecord,
    FiscalPeriod,
    FiscalPeriodReopenApproval,
    FiscalYear,
    FundMovement,
    FundPool,
    JournalBatch,
    JournalLine,
    ManualJournalVoucher,
    ManualJournalVoucherLine,
)
from apps.finance.services import lots, records
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction
from tests.conftest import as_probe, context_of, grant, register_scope
from tests.finance.support import REASON, Treasury, across, at, fresh, new_event, new_pool, on_event
from tests.people import new_account

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_authz,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database", "probe_role"),
]
# Account, debit, credit, and the currency when it is not shillings.
Side = tuple[str, int, int] | tuple[str, int, int, str]
FEES: list[Side] = [("5810", 500, 0), ("2010", 0, 500)]
ENTRIES: list[type[Model]] = [JournalBatch, JournalLine]


def server(by: AppUser) -> ActorContext:
    """The server's rights, in this person's name."""
    return replace(context_of(by), is_system=True)


def later() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def settle() -> None:
    """Run the checks that otherwise wait for the end of the transaction."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def this_month() -> FiscalPeriod:
    today = local_day(timezone.now())
    return FiscalPeriod.objects.exclude(number=13).get(starts_on__lte=today, ends_on__gte=today)


def line(batch: JournalBatch, position: int, side: Side) -> JournalLine:
    account, debit, credit = side[:3]
    currency = side[3] if len(side) == 4 else "KES"
    rate = FX_RATE_SCALE if currency == "KES" else 2 * FX_RATE_SCALE
    return JournalLine.objects.create(
        batch=batch,
        position=position,
        account=ChartOfAccount.objects.get(code=account),
        currency=currency,
        debit_minor=debit,
        credit_minor=credit,
        functional_debit_minor=debit * rate // FX_RATE_SCALE,
        functional_credit_minor=credit * rate // FX_RATE_SCALE,
        fx_rate_scaled=rate,
    )


# What an entry shares with the voucher it follows.
SHARED = ("committee_id", "committee_scope_kind", "is_safeguarding_sealed")


def approved(
    by: AppUser, sides: Sequence[Side], period: FiscalPeriod, day: date, **shared: Any
) -> ManualJournalVoucher:
    """A voucher with these lines, prepared by someone else."""
    preparer, now = new_account("Preparer"), timezone.now()
    with rls_transaction(server(preparer)):
        voucher = ManualJournalVoucher.objects.create(
            description="Bank fees", fiscal_period=period, accounting_date=day, prepared_by=preparer, **shared
        )
        for position, side in enumerate(sides, start=1):
            ManualJournalVoucherLine.objects.create(
                voucher=voucher,
                position=position,
                account=ChartOfAccount.objects.get(code=side[0]),
                currency=side[3] if len(side) == 4 else "KES",
                debit_minor=side[1],
                credit_minor=side[2],
            )
        voucher.submit(now)
    voucher.approve(by, now)
    return voucher


def write(by: AppUser, sides: Sequence[Side] = FEES, **extra: Any) -> JournalBatch:
    """An entry written past every service. Call it with the server's rights. It follows an approved voucher, unless
    ``extra`` says what it follows."""
    later()
    period = extra.pop("fiscal_period", None) or this_month()
    values: dict[str, Any] = {
        "source_kind": "BANK_FEE_ADJUSTMENT",
        "description": "Bank fees",
        "fiscal_period": period,
        "accounting_date": period.starts_on,
        "line_count": len(sides),
        "posted_by": by,
        **extra,
    }
    if not {"voucher", "source_movement", "origin_batch"} & extra.keys():
        shared = {name: values[name] for name in SHARED if name in values}
        values["voucher"] = approved(by, sides, period, values["accounting_date"], **shared)
    batch = JournalBatch.objects.create(**values)
    for position, side in enumerate(sides, start=1):
        line(batch, position, side)
    return batch


def written(by: AppUser, sides: Sequence[Side] = FEES, **extra: Any) -> JournalBatch:
    with rls_transaction(server(by)):
        batch = write(by, sides, **extra)
        settle()
        return batch


def refused(by: AppUser, change: Callable[[], object], match: str = "", sqlstate: str = "42501") -> None:
    def change_and_finish() -> None:
        with rls_transaction(server(by)):
            change()
            settle()

    with pytest.raises(DatabaseError, match=match or None) as caught:
        change_and_finish()
    assert getattr(caught.value.__cause__, "sqlstate", "") == sqlstate


# --- An entry -------------------------------------------------------------------------------------


def test_a_balanced_entry_is_kept(treasury: Treasury) -> None:
    batch = written(treasury.keeper, [("5810", 500, 0), ("5810", 300, 0, "USD"), ("2010", 0, 300, "USD"), FEES[1]])
    with rls_transaction(SYSTEM_CONTEXT):
        assert batch.lines.count() == 4


@pytest.mark.parametrize(
    ("sides", "extra", "constraint"),
    [
        ([("5810", 500, 0), ("2010", 0, 499)], {}, "finance_batch_balances"),
        ([("5810", 500, 0), ("2010", 500, 0)], {}, "finance_batch_balances"),
        # Worth the same in shillings, and still a dollar debit against a shilling credit.
        ([("5810", 500, 0, "USD"), ("2010", 0, 1_000)], {}, "finance_batch_balances"),
        ([("5810", 500, 0)], {"line_count": 2}, "finance_batch_lines_complete"),
        ([], {"line_count": 2}, "finance_batch_lines_complete"),
        (FEES, {"line_count": 3}, "finance_batch_lines_complete"),
        ([("5400", 500, 0), ("2010", 0, 500)], {}, "finance_batch_accounts_take_entries"),
        ([("1010-USD", 500, 0), ("2010", 0, 500)], {}, "finance_batch_accounts_in_currency"),
    ],
)
def test_an_entry_that_does_not_add_up_is_refused_at_commit(
    treasury: Treasury, sides: list[Side], extra: dict[str, Any], constraint: str
) -> None:
    with pytest.raises(IntegrityError) as caught:
        written(treasury.keeper, sides, **extra)
    assert caught.value.__cause__ is not None
    assert caught.value.__cause__.diag.constraint_name == constraint  # type: ignore[attr-defined]


def test_an_entry_is_checked_at_once_unless_the_writer_asks_to_wait(treasury: Treasury) -> None:
    treasury.record()

    def alone() -> None:
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        period = this_month()
        JournalBatch.objects.create(
            source_kind="EVENT_RECORD",
            origin_batch=JournalBatch.objects.get(),
            description="Event expense",
            fiscal_period=period,
            accounting_date=period.starts_on,
            line_count=2,
            posted_by=treasury.keeper,
        )

    refused(treasury.keeper, alone, "at least two lines", "23514")


def test_an_entry_for_an_event_record_names_the_first_one_made_for_it(treasury: Treasury) -> None:
    row = treasury.record()
    records.update_record(treasury.budgeter, row.pk, {"amount_minor": 7}, expected=at(row.version), now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        later_one = JournalBatch.objects.get(origin_batch__isnull=False)
    for origin in (written(treasury.keeper), later_one):
        follow = partial(write, treasury.keeper, source_kind="EVENT_RECORD", origin_batch=origin)
        refused(treasury.keeper, follow, "names that record, or the first entry made for it", "23514")


def test_no_line_joins_an_entry_that_is_in_the_ledger(treasury: Treasury) -> None:
    batch = written(treasury.keeper)

    def add_two() -> None:
        later()
        line(batch, 3, ("5810", 1, 0))
        line(batch, 4, ("2010", 0, 1))

    refused(treasury.keeper, add_two, "all of them from the start", "23514")


@pytest.mark.parametrize("model", ENTRIES)
@pytest.mark.parametrize("statement", ["UPDATE {t} SET id = id", "DELETE FROM {t}", "TRUNCATE {t} CASCADE"])
def test_the_ledger_refuses_update_delete_and_truncate(treasury: Treasury, model: type[Model], statement: str) -> None:
    written(treasury.keeper)
    table = model._meta.db_table
    with connection.cursor() as cursor:
        # The table cannot be altered while checks on the new rows are still waiting.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        # The test setup switches these off so that it can empty tables between tests.
        cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER {table}_no_truncate")
    for actor in (SYSTEM_CONTEXT, server(treasury.keeper)):
        with (
            pytest.raises(DatabaseError) as caught,
            rls_transaction(actor),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(statement.format(t=table))
        assert getattr(caught.value.__cause__, "sqlstate", "") == "42501"
    with rls_transaction(SYSTEM_CONTEXT):
        assert model._default_manager.exists()


def test_an_entry_names_whoever_posts_it(treasury: Treasury) -> None:
    refused(
        treasury.keeper, lambda: write(treasury.keeper, posted_by=treasury.second), "names the person who posted it"
    )


@pytest.mark.parametrize(
    "kind", ["POOL_DEPOSIT", "POOL_WITHDRAWAL", "ALLOCATION_DISBURSEMENT", "FX_CONVERSION", "BANK_FEE_ADJUSTMENT"]
)
def test_an_entry_names_the_money_or_the_voucher_it_follows(treasury: Treasury, kind: str) -> None:
    refused(
        treasury.keeper,
        lambda: write(treasury.keeper, source_kind=kind, voucher=None),
        "finance_batch_names_what_it_follows",
        "23514",
    )


def test_a_bank_account_changes_only_with_the_pools(treasury: Treasury) -> None:
    sides: list[Side] = [("5810", 500, 0), ("1020-KES", 0, 500)]
    refused(treasury.keeper, lambda: write(treasury.keeper, sides), "only when money of a pool moves", "23514")


# --- Fiscal periods -------------------------------------------------------------------------------


def soft_closed(treasury: Treasury, ago: timedelta = timedelta()) -> FiscalPeriod:
    at = timezone.now() - ago
    with rls_transaction(server(treasury.keeper)):
        period = this_month()
        period.soft_close(treasury.keeper, at)
        return period


def closed_for_good(treasury: Treasury) -> FiscalPeriod:
    period = soft_closed(treasury)
    with rls_transaction(server(treasury.keeper)):
        period.ask_to_close(treasury.keeper, timezone.now())
    with rls_transaction(server(treasury.second)):
        period.hard_close(treasury.second, timezone.now())
    return period


def opened_again(treasury: Treasury, ago: timedelta, hours: int = 48) -> FiscalPeriod:
    """A period that two people opened again this long ago."""
    period = soft_closed(treasury, ago + timedelta(minutes=2))
    asked_at, opened_at = (timezone.now() - ago - timedelta(minutes=wait) for wait in (1, 0))
    with rls_transaction(server(treasury.keeper)):
        asked = FiscalPeriodReopenApproval.objects.create(
            fiscal_period=period,
            reason=REASON,
            hours=hours,
            requested_by=treasury.keeper,
            created_at=asked_at,
            updated_at=asked_at,
        )
    with rls_transaction(server(treasury.second)):
        until = asked.approve(treasury.second, opened_at)
        period.reopen(until, opened_at)
    return period


def test_an_entry_is_dated_within_its_period(treasury: Treasury) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        period = this_month()
    for day in (period.starts_on - timedelta(days=1), period.ends_on + timedelta(days=1)):
        refused(treasury.keeper, partial(write, treasury.keeper, accounting_date=day), "dated within")
    written(treasury.keeper, accounting_date=period.ends_on)


def test_a_period_closed_for_good_takes_no_entry(treasury: Treasury) -> None:
    period = closed_for_good(treasury)
    refused(treasury.keeper, lambda: write(treasury.keeper, fiscal_period=period), "closed fiscal period")


def test_a_period_that_is_being_closed_takes_no_daily_entry(treasury: Treasury) -> None:
    period = soft_closed(treasury)
    refused(treasury.keeper, lambda: write(treasury.keeper, fiscal_period=period), "only the entries that close it")
    written(treasury.keeper, fiscal_period=period, source_kind="YEAR_END_CLOSE")


def test_an_open_again_period_refuses_an_entry_a_millisecond_after_its_forty_eight_hours(treasury: Treasury) -> None:
    period = opened_again(treasury, timedelta(hours=48, milliseconds=1))
    assert period.reopen_expires_at is not None
    refused(treasury.keeper, lambda: write(treasury.keeper, fiscal_period=period), "has run out")


def test_an_open_again_period_takes_entries_until_then(treasury: Treasury) -> None:
    period = opened_again(treasury, timedelta(hours=47, minutes=50))
    written(treasury.keeper, fiscal_period=period)


def test_a_closed_period_never_opens_without_a_second_person(treasury: Treasury) -> None:
    period = closed_for_good(treasury)
    until = timezone.now() + timedelta(hours=48)
    refused(treasury.keeper, lambda: period.reopen(until, timezone.now()), "two people agreed")

    def alone() -> None:
        now = timezone.now()
        asked = FiscalPeriodReopenApproval.objects.create(
            fiscal_period=period, reason=REASON, requested_by=treasury.keeper, created_at=now, updated_at=now
        )
        asked.approve(treasury.keeper, now)

    refused(treasury.keeper, alone, "finance_reopen_allowed_by_another", "23514")


def test_nobody_closes_a_period_for_good_alone(treasury: Treasury) -> None:
    period = soft_closed(treasury)
    with rls_transaction(server(treasury.keeper)):
        period.ask_to_close(treasury.keeper, timezone.now())
    refused(
        treasury.keeper,
        lambda: period.hard_close(treasury.keeper, timezone.now()),
        "finance_period_closed_by_two_people",
        "23514",
    )


def test_no_two_years_share_a_day(treasury: Treasury) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        year = FiscalYear.objects.get()

    def another(starts_on: date) -> FiscalYear:
        return FiscalYear.objects.create(
            name=f"Year {uuid.uuid4().hex[:8]}",
            starts_on=starts_on,
            ends_on=starts_on + timedelta(days=364),
            created_by=treasury.keeper,
        )

    refused(treasury.keeper, lambda: another(year.ends_on), "share a day")
    refused(treasury.keeper, lambda: another(year.starts_on - timedelta(days=364)), "share a day")
    with rls_transaction(server(treasury.keeper)):
        another(year.ends_on + timedelta(days=1))


# --- Undoing an entry -----------------------------------------------------------------------------


def reversal_voucher(by: AppUser, batch: JournalBatch) -> ManualJournalVoucher:
    with rls_transaction(server(by)):
        return ManualJournalVoucher.objects.create(
            description=REASON,
            reverses_batch=batch,
            status="PENDING_APPROVAL",
            submitted_at=timezone.now(),
            prepared_by=by,
        )


def reverse(
    by: AppUser, batch: JournalBatch, voucher: ManualJournalVoucher | None, sides: Sequence[Side]
) -> JournalBatch:
    if voucher is not None:
        fresh(voucher).approve(by, timezone.now())
    return write(by, sides, source_kind="REVERSAL", reverses_batch=batch, voucher=voucher)


MIRROR: list[Side] = [("5810", 0, 500), ("2010", 500, 0)]


def test_an_entry_is_undone_once_by_its_exact_mirror(treasury: Treasury) -> None:
    batch = written(treasury.keeper)
    voucher = reversal_voucher(treasury.keeper, batch)
    wrong: list[list[Side]] = [
        [("5810", 0, 499), ("2010", 499, 0)],
        [("5810", 500, 0), ("2010", 0, 500)],
        [("2010", 500, 0), ("5810", 0, 500)],
        [("5820", 0, 500), ("2010", 500, 0)],
        [("5810", 0, 500), ("2010", 400, 0), ("2010", 100, 0)],
    ]
    for sides in wrong:
        refused(
            treasury.second,
            partial(reverse, treasury.second, batch, voucher, sides),
            "swaps the lines",
            "23514",
        )
    with rls_transaction(server(treasury.second)):
        contra = reverse(treasury.second, batch, voucher, MIRROR)
        settle()
    refused(treasury.second, lambda: reverse(treasury.second, batch, None, MIRROR), "reverses_batch_id", "23505")
    refused(treasury.second, lambda: reverse(treasury.second, contra, None, FEES), "undone where it came from", "23514")


def test_an_entry_is_never_undone_without_a_voucher_two_people_agreed(treasury: Treasury) -> None:
    batch = written(treasury.keeper)
    refused(treasury.keeper, lambda: reverse(treasury.keeper, batch, None, MIRROR), "by two people", "23514")
    voucher = reversal_voucher(treasury.keeper, batch)
    refused(
        treasury.keeper,
        lambda: reverse(treasury.keeper, batch, voucher, MIRROR),
        "finance_voucher_approved_by_another",
        "23514",
    )


def test_an_approved_voucher_and_its_entry_come_together(treasury: Treasury) -> None:
    batch = written(treasury.keeper)
    voucher = reversal_voucher(treasury.keeper, batch)
    refused(treasury.second, lambda: fresh(voucher).approve(treasury.second, timezone.now()), "has its entry", "23514")


# --- Fund pools and event records -----------------------------------------------------------------


def moved(by: AppUser, pool: FundPool, amount: int, group: uuid.UUID, kind: str, **extra: Any) -> FundMovement:
    return FundMovement.objects.create(
        transfer_group_id=group,
        kind=kind,
        currency="KES",
        delta_minor=amount,
        fund_pool=pool,
        recorded_by=by,
        recorded_at=timezone.now(),
        **extra,
    )


def test_money_never_moves_without_an_entry_for_the_same_amount(treasury: Treasury) -> None:
    def deposit(sides: Sequence[Side] | None) -> None:
        later()
        leg = moved(treasury.keeper, treasury.pool, 700, uuid.uuid4(), "POOL_DEPOSIT")
        treasury.pool.balance_minor = 700
        type(treasury.pool).objects.filter(pk=treasury.pool.pk).update(balance_minor=700, version=2)
        lots.add(leg, Basis(700, 700, 700), origin=Currency.KES)
        if sides is not None:
            write(treasury.keeper, sides, source_kind="POOL_DEPOSIT", source_movement=leg)

    refused(treasury.keeper, lambda: deposit(None), "money that moved has its entry", "23514")
    short: list[Side] = [("1020-KES", 600, 0), ("4010", 0, 600)]
    refused(treasury.keeper, lambda: deposit(short), "change by what the fund pools do", "23514")
    with rls_transaction(server(treasury.keeper)):
        deposit([("1020-KES", 700, 0), ("4010", 0, 700)])
        settle()


def test_a_payment_is_never_counted_twice(treasury: Treasury) -> None:
    row = treasury.paid()
    with rls_transaction(SYSTEM_CONTEXT):
        other_leg = FundMovement.objects.get(allocation=row, fund_pool__isnull=True)
    sides: list[Side] = [("5120", row.amount_minor, 0), ("1020-KES", 0, row.amount_minor)]
    refused(
        treasury.keeper,
        lambda: write(treasury.keeper, sides, source_kind="ALLOCATION_DISBURSEMENT", source_movement=other_leg),
        "a movement has one entry",
        "23514",
    )


def test_a_payment_is_counted_on_the_account_of_its_category(treasury: Treasury) -> None:
    meals, travel = treasury.line(), treasury.line()
    row = treasury.record(budget_line_id=meals.pk)
    lines = EventBudgetLine.objects.filter(pk=meals.pk)
    refused(treasury.budgeter, lambda: lines.update(category="TRAVEL", version=2), "account of its category", "23514")
    with rls_transaction(server(treasury.budgeter)):
        EventBudgetLine.objects.filter(pk=travel.pk).update(category="TRAVEL", version=2)
        settle()
    refused(
        treasury.budgeter,
        lambda: FinancialRecord.objects.filter(pk=row.pk).update(budget_line_id=travel.pk, version=2),
        "on its account",
        "23514",
    )


def test_an_active_record_never_loses_its_entry(treasury: Treasury) -> None:
    row = treasury.record()
    changes: list[dict[str, Any]] = [{"amount_minor": 1}, {"kind": "INCOME"}, {"currency": "USD"}]
    for change in changes:
        refused(
            treasury.budgeter,
            partial(FinancialRecord.objects.filter(pk=row.pk).update, version=2, **change),
            "exactly one entry that stands",
            "23514",
        )


# --- Who reads it ---------------------------------------------------------------------------------


def seen(ctx: ActorContext | None, *models: type[Model]) -> list[int]:
    with as_probe(ctx):
        return [model._default_manager.count() for model in models]


def committee_officer(committee: ScopeNode, role: Role = Role.FINANCE_OFFICER) -> AppUser:
    user = new_account("Committee finance")
    grant(user, role, ScopeType.COMMITTEE, scope_id=committee.pk, scope_ref=committee.name)
    return user


REFERENCE: list[type[Model]] = [ChartOfAccount, FiscalYear, FiscalPeriod]


def test_treasury_staff_read_the_ledger_and_nobody_else_does(treasury: Treasury) -> None:
    written(treasury.keeper)
    for role in (Role.FINANCE_OFFICER, Role.FINANCE_APPROVER, Role.LEADERSHIP_COORDINATOR, Role.US_BOARD_LIAISON):
        assert seen(context_of(across(role)), *ENTRIES) == [1, 2], role
    outsiders = [
        treasury.drafter,
        treasury.budgeter,
        across(Role.SYSTEM_ADMIN),
        across(Role.SCHOLARSHIP_REVIEWER),
        on_event(Role.LEADERSHIP_COORDINATOR, new_event()),
    ]
    for user in outsiders:
        assert seen(context_of(user), *ENTRIES, *REFERENCE) == [0] * 5, user.display_name
    assert seen(None, *ENTRIES, *REFERENCE) == [0] * 5


def test_someone_who_chose_no_grant_reads_nothing(treasury: Treasury) -> None:
    written(treasury.keeper)
    everything: list[type[Model]] = [*ENTRIES, *REFERENCE, ManualJournalVoucher, ManualJournalVoucherLine]
    assert seen(replace(context_of(treasury.keeper), active_grant_id=None), *everything) == [0] * len(everything)


def test_committee_finance_staff_read_the_entries_of_their_own_committee(treasury: Treasury) -> None:
    mine, other = (register_scope(ScopeType.COMMITTEE, f"Committee {uuid.uuid4().hex[:6]}") for _ in range(2))
    entry = written(treasury.keeper, committee_id=mine.pk, committee_scope_kind="COMMITTEE")
    written(treasury.keeper, committee_id=other.pk, committee_scope_kind="COMMITTEE")
    written(treasury.keeper)
    with as_probe(context_of(committee_officer(mine))):
        assert list(JournalBatch.objects.values_list("pk", flat=True)) == [entry.pk]
        assert set(JournalLine.objects.values_list("batch_id", flat=True)) == {entry.pk}
        assert ChartOfAccount.objects.exists()
    assert seen(context_of(committee_officer(mine, Role.COMMITTEE_MEMBER)), *ENTRIES) == [0, 0]
    assert seen(context_of(treasury.keeper), JournalBatch) == [3]


def test_an_entry_never_names_an_event_as_its_committee(treasury: Treasury) -> None:
    with pytest.raises(IntegrityError):
        written(treasury.keeper, committee_id=treasury.event.pk, committee_scope_kind="COMMITTEE")


def test_a_sealed_entry_and_its_voucher_are_shown_only_to_someone_cleared_for_safeguarding(treasury: Treasury) -> None:
    written(treasury.keeper, is_safeguarding_sealed=True)
    everything: list[type[Model]] = [*ENTRIES, ManualJournalVoucher, ManualJournalVoucherLine]
    assert seen(context_of(treasury.keeper), *everything) == [0, 0, 0, 0]
    for role in (Role.FINANCE_OFFICER, Role.FINANCE_APPROVER, Role.US_BOARD_LIAISON):
        assert seen(context_of(across(role, has_safeguarding_grant=True)), *everything) == [1, 2, 1, 2], role


def test_no_role_writes_to_the_ledger_directly(treasury: Treasury) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        period, account = this_month(), ChartOfAccount.objects.get(code="5810")
    keeper = context_of(treasury.keeper)
    attempts: list[Callable[[], object]] = [
        lambda: ChartOfAccount.objects.create(code="9999", name="Mine", account_type="ASSET", normal_balance="DEBIT"),
        lambda: JournalBatch.objects.create(
            source_kind="BANK_FEE_ADJUSTMENT",
            description="Mine",
            fiscal_period=period,
            accounting_date=period.starts_on,
            line_count=2,
            posted_by=treasury.keeper,
        ),
        lambda: FiscalYear.objects.create(
            name="Mine", starts_on=date(2040, 1, 1), ends_on=date(2040, 12, 31), created_by=treasury.keeper
        ),
    ]
    for attempt in attempts:
        with pytest.raises(DatabaseError, match="row-level security"), transaction.atomic(), as_probe(keeper):
            attempt()
    with as_probe(keeper):
        assert ChartOfAccount.objects.filter(pk=account.pk).update(name="Mine") == 0
        assert FiscalPeriod.objects.filter(pk=period.pk).update(status="HARD_CLOSED") == 0


@pytest.mark.parametrize("field", ["code", "account_type", "currency_lock", "is_system_control"])
def test_what_an_account_is_never_changes(treasury: Treasury, field: str) -> None:
    value: object = {"code": "5811", "account_type": "ASSET", "currency_lock": "USD", "is_system_control": True}[field]
    refused(
        treasury.keeper,
        lambda: ChartOfAccount.objects.filter(code="5810").update(version=2, **{field: value}),
    )


def test_every_check_of_an_entry_waits_when_asked_to(treasury: Treasury) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname, tgdeferrable, tginitdeferred FROM pg_trigger WHERE tgname = ANY (%s)",
            [[name for name, *_ in CHECKS]],
        )
        found = {name: (deferrable, deferred) for name, deferrable, deferred in cursor.fetchall()}
    assert set(found) == {name for name, *_ in CHECKS}
    assert all(deferrable for deferrable, _ in found.values())
    assert found["finance_batch_reconciles"] == (True, False)


def test_money_moves_between_two_pools_of_one_currency(treasury: Treasury) -> None:
    other = new_pool(treasury.keeper, Currency.KES)
    treasury.fund(60_000)
    row = treasury.granted(60_000)

    def transfer(received: int, target: FundPool, *, counted_twice: bool = False) -> None:
        later()
        group, now = uuid.uuid4(), timezone.now()
        type(row).objects.filter(pk=row.pk).update(
            status="EXECUTED", executed_by=treasury.third, executed_at=now, version=fresh(row).version + 1
        )
        out = moved(treasury.third, treasury.pool, -60_000, group, "POOL_WITHDRAWAL", withdrawal_id=row.pk)
        into = moved(treasury.third, target, received, group, "POOL_DEPOSIT")
        lots.draw(out)
        lots.add(into, Basis(received, received, received), origin=Currency.KES)
        for pool, balance in ((treasury.pool, 0), (other, received)):
            kept = fresh(pool)
            type(kept).objects.filter(pk=kept.pk).update(balance_minor=balance, version=kept.version + 1)
        sides: list[Side] = [("1020-KES", received, 0), ("1020-KES", 0, received)]
        write(treasury.third, sides, source_kind="POOL_WITHDRAWAL", source_movement=out)
        if counted_twice:
            write(treasury.third, sides, source_kind="POOL_DEPOSIT", source_movement=into)

    refused(treasury.third, lambda: transfer(59_999, other), "", "23514")
    refused(treasury.third, lambda: transfer(60_000, other, counted_twice=True), "a movement has one entry", "23514")
    with rls_transaction(server(treasury.third)):
        transfer(60_000, other)
        settle()
    assert (fresh(treasury.pool).balance_minor, fresh(other).balance_minor) == (0, 60_000)
