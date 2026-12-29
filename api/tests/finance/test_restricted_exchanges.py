"""Restricted money stays restricted when it is exchanged into another pool or posted to the ledger."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.finance.domain.budget_governance import BudgetHierarchyLevel, RestrictionKind
from apps.finance.domain.enums import BudgetCategory, FxTransferStatus
from apps.finance.domain.errors import InsufficientFundsError, PoolRestrictionError
from apps.finance.domain.fx import CASH_ACCOUNTS, FX_RATE_SCALE
from apps.finance.models import (
    BudgetLine,
    ChartOfAccount,
    EventBudgetLine,
    FundMovement,
    FundPool,
    FXConversionTransfer,
    FXRateQuote,
    JournalBatch,
    JournalLine,
)
from apps.finance.services import budget_lines, committee_budgets, fx_transfers, pools
from apps.identity.models import AppUser
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction
from tests.conftest import context_of
from tests.finance.budget_support import ADMIN_PLAN, Board, figures, funded, lines_of, new_board
from tests.finance.support import REASON, Treasury, at, balance_matches, count, new_pool

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
KES, USD = Currency.KES, Currency.USD
RATE = 129 * FX_RATE_SCALE + FX_RATE_SCALE // 2
MEALS: dict[str, Any] = {
    "kind": RestrictionKind.DONOR_RESTRICTED_PURPOSE,
    "allowed_categories": frozenset({BudgetCategory.MEALS}),
}
CAPPED: dict[str, Any] = {"kind": RestrictionKind.BOARD_DESIGNATED, "max_admin_overhead_bps": 1_000}


@pytest.fixture
def board(db: None) -> Board:
    return new_board()


@pytest.fixture
def rate(treasury: Treasury) -> FXRateQuote:
    return treasury.quote(USD, KES, RATE)


def _server(by: AppUser) -> ActorContext:
    """The server's rights, in this person's name."""
    return context_of(by).as_system()


def _wire(by: AppUser, source: FundPool, dest: FundPool, quote: FXRateQuote) -> FXConversionTransfer:
    """Straight at the table, past every check of the services."""
    with rls_transaction(_server(by)):
        return FXConversionTransfer.objects.create(
            source_pool=source,
            source_currency="USD",
            dest_pool=dest,
            dest_currency="KES",
            rate_quote=quote,
            rate_scaled=quote.rate_scaled,
            source_debited_minor=1_000,
            net_converted_minor=1_000,
            gross_dest_minor=129_500,
            settled_dest_minor=129_500,
            initiated_by=by,
        )


def test_restricted_money_is_not_exchanged_into_a_looser_pool(treasury: Treasury, rate: FXRateQuote) -> None:
    given = funded(1_000_000, USD, **MEALS)
    for looser in (treasury.pool, funded(currency=KES, **CAPPED)):
        with pytest.raises(PoolRestrictionError):
            treasury.started(given, looser, rate, 1_000)
        with pytest.raises(DatabaseError, match="looser conditions") as caught:
            _wire(treasury.keeper, given, looser, rate)
        assert getattr(caught.value.__cause__, "sqlstate", "") == "42501"
    assert count(FXConversionTransfer) == 0
    assert balance_matches(given) == 1_000_000


def test_restricted_money_is_exchanged_into_a_pool_that_is_as_strict(treasury: Treasury, rate: FXRateQuote) -> None:
    given, kept = funded(1_000_000, USD, **MEALS), funded(currency=KES, **MEALS)
    before = kept.balance_minor
    row = treasury.settle(treasury.agreed(treasury.started(given, kept, rate, 1_000, source_wire_fee_minor=100)))
    assert row.status == FxTransferStatus.SETTLED
    assert balance_matches(given) == 999_000
    assert balance_matches(kept) == before + row.settled_dest_minor


def test_promised_money_is_not_exchanged(treasury: Treasury, board: Board, rate: FXRateQuote) -> None:
    dollars = funded(1_000, USD)
    line = lines_of(board.active(currency=USD))[0]
    board.encumber(line, dollars, 600)
    row = treasury.agreed(treasury.started(dollars, treasury.pool, rate, 500))
    with pytest.raises(InsufficientFundsError):
        treasury.settle(row)
    assert balance_matches(dollars) == 1_000


def test_an_exchange_does_not_double_what_may_go_to_overhead(
    treasury: Treasury, board: Board, rate: FXRateQuote
) -> None:
    given, kept = funded(100_000, USD, **CAPPED), funded(1, KES, **CAPPED)
    line = lines_of(board.active(ADMIN_PLAN, currency=USD))[0]
    row = treasury.agreed(treasury.started(given, kept, rate, 50_000))
    board.encumber(line, given, 10_000)
    with pytest.raises(PoolRestrictionError):
        treasury.settle(row)
    with pytest.raises(PoolRestrictionError):
        treasury.started(given, kept, rate, 1_000)
    with pytest.raises(DatabaseError, match="share of the money that may go to overhead"):
        _wire(treasury.keeper, given, kept, rate)
    # Giving up on it stays possible.
    row = fx_transfers.cancel_fx_transfer(treasury.keeper, row.pk, REASON, expected=at(row.version), now=timezone.now())
    assert row.status == FxTransferStatus.CANCELLED


def test_overhead_is_counted_on_what_is_left_after_an_exchange(
    treasury: Treasury, board: Board, rate: FXRateQuote
) -> None:
    given, kept = funded(100_000, USD, **CAPPED), funded(1, KES, **CAPPED)
    line = lines_of(board.active(ADMIN_PLAN, currency=USD))[0]
    treasury.settle(treasury.agreed(treasury.started(given, kept, rate, 50_000)))
    with pytest.raises(PoolRestrictionError):
        board.encumber(line, given, 5_001)
    board.encumber(line, given, 5_000)


def test_a_pool_is_kept_in_the_account_its_payments_are_posted_to(treasury: Treasury) -> None:
    for currency in Currency:
        pool = new_pool(treasury.keeper, currency)
        with rls_transaction(SYSTEM_CONTEXT):
            assert FundPool.objects.get(pk=pool.pk).asset_account.code == CASH_ACCOUNTS[currency]


def test_a_pool_is_not_kept_in_an_account_of_another_currency(treasury: Treasury) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        dollars = ChartOfAccount.objects.get(code=CASH_ACCOUNTS[USD])
    with pytest.raises(DatabaseError, match="asset account of its own"), rls_transaction(_server(treasury.keeper)):
        FundPool.objects.create(
            code="WRONG", name="Wrong", currency="KES", asset_account=dollars, created_by=treasury.keeper
        )


# --- The ledger -----------------------------------------------------------------------------------


def _with_a_ceiling(board: Board, treasury: Treasury) -> tuple[BudgetLine, EventBudgetLine]:
    budget = board.active(
        committee_budgets.PlannedLine(BudgetCategory.MEALS, "Lunches", 100_000),
        level=BudgetHierarchyLevel.EVENT,
        subject_id=treasury.event.pk,
    )
    [ceiling] = lines_of(budget)
    line = treasury.line()
    return ceiling, budget_lines.update_line(
        treasury.budgeter,
        line.pk,
        {"governance_line_id": ceiling.pk},
        expected=at(line.version),
        now=timezone.now(),
    )


def test_a_payment_under_a_budget_is_posted_and_carries_its_cost(treasury: Treasury, board: Board) -> None:
    ceiling, line = _with_a_ceiling(board, treasury)
    given = funded(200_000, **MEALS, allowed_committee_ids=frozenset({board.place.pk}))
    row = treasury.pay(treasury.approved(budget_line_id=line.pk), pool=given)
    assert figures(ceiling) == (100_000, 0, 60_000)
    assert balance_matches(given) == 140_000
    with rls_transaction(SYSTEM_CONTEXT):
        leg = FundMovement.objects.get(allocation=row, fund_pool=given)
        costs = JournalLine.objects.filter(batch__source_movement=leg, account__code__startswith="5")
        assert [one.debit_minor for one in costs] == [60_000]


def _charge(leg: FundMovement, code: str) -> None:
    """Add a cost to the entry of a movement, past every check of the services."""
    JournalLine.objects.create(
        batch=JournalBatch.objects.get(source_movement=leg),
        position=9,
        account=ChartOfAccount.objects.get(code=code),
        currency=leg.currency,
        debit_minor=1,
        functional_debit_minor=1,
        fx_rate_scaled=FX_RATE_SCALE,
    )


@pytest.mark.parametrize(
    ("conditions", "words"),
    [
        pytest.param(MEALS, "other kinds of cost", id="category"),
        pytest.param(
            {"kind": RestrictionKind.DONOR_RESTRICTED_PURPOSE, "allowed_committee_ids": frozenset({uuid.uuid4()})},
            "other committees",
            id="committee",
        ),
        pytest.param(
            {"kind": RestrictionKind.DONOR_RESTRICTED_TIME, "available_from": date(2200, 1, 1)},
            "another time",
            id="time",
        ),
        pytest.param({}, "", id="unrestricted"),
    ],
)
def test_the_ledger_takes_no_cost_that_restricted_money_may_not_pay(
    treasury: Treasury, monkeypatch: pytest.MonkeyPatch, conditions: dict[str, Any], words: str
) -> None:
    monkeypatch.setattr(pools, "_require_committees", lambda caller, restriction: None)
    given = funded(100_000, **conditions)
    with rls_transaction(SYSTEM_CONTEXT):
        leg = FundMovement.objects.get(fund_pool=given)

    def charge() -> None:
        with rls_transaction(_server(treasury.keeper)), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")
            _charge(leg, "5220")
            transaction.set_rollback(True)

    if words:
        with pytest.raises(DatabaseError, match=words) as caught:
            charge()
        assert getattr(caught.value.__cause__, "sqlstate", "") == "42501"
    else:
        charge()
