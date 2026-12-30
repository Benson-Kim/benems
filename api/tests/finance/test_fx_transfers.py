"""Exchange rates, wires between currencies, and the cost that payments carry out of a pool."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta

import pytest
from django.db import DatabaseError, connection
from django.db.models import Sum
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.finance.domain.enums import FxTransferStatus
from apps.finance.domain.errors import (
    InsufficientFundsError,
    InvalidTransitionError,
    QuoteCorrectedError,
    QuoteExpiredError,
    QuoteNotApprovedError,
    RateMissingError,
)
from apps.finance.domain.fx import FX_RATE_SCALE
from apps.finance.domain.rules import local_day
from apps.finance.models import (
    FundMovement,
    FundPool,
    FXLot,
    FXLotConsumption,
    FXLotRestoration,
    JournalBatch,
    JournalLine,
)
from apps.finance.selectors import exchange
from apps.finance.services import fx_quotes, fx_transfers, lots, pools
from apps.finance.services.rates import QuotedRates, latest_quote
from apps.platform.domain.errors import ConflictError, PermissionDeniedError, ValidationError
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import PROBE_ROLE
from tests.finance.support import REASON, Treasury, at, balance_matches, count, fresh, new_pool

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
KES, USD, EUR = Currency.KES, Currency.USD, Currency.EUR
RATE = 129 * FX_RATE_SCALE + FX_RATE_SCALE // 2
Basis = tuple[int, int, int]
MOVEMENTS = "finance_fundmovement"


@pytest.fixture
def dollars(treasury: Treasury) -> FundPool:
    pool = new_pool(treasury.keeper, USD)
    treasury.fund(1_000_000, pool)
    return pool


def lots_of(pool: FundPool) -> list[tuple[str, Basis, Basis]]:
    """Where each lot came from, what it started with and what it has left, oldest first."""
    with rls_transaction(SYSTEM_CONTEXT):
        rows = FXLot.objects.filter(fund_pool=pool).order_by(*lots.OLDEST_FIRST)
        return [
            (
                row.origin_currency,
                (row.acquired_lot_minor, row.acquired_origin_basis_minor, row.acquired_functional_kes_minor),
                (row.remaining_lot_minor, row.remaining_origin_basis_minor, row.remaining_functional_kes_minor),
            )
            for row in rows
        ]


def cost_of(movement: FundMovement) -> list[tuple[str, int, int, int]]:
    with rls_transaction(SYSTEM_CONTEXT):
        return [
            (one.lot.origin_currency, one.lot_minor, one.origin_basis_minor, one.functional_kes_minor)
            for one in FXLotConsumption.objects.filter(movement=movement).select_related("lot").order_by("position")
        ]


# --- Rates ----------------------------------------------------------------------------------------


def test_the_first_rate_of_a_pair_waits_for_a_second_person(treasury: Treasury) -> None:
    row = treasury.quote(USD, KES, RATE, approved=False)
    assert (row.needs_approval, row.is_usable) == (True, False)
    with pytest.raises(PermissionDeniedError):
        fx_quotes.approve_quote(treasury.keeper, row.pk, expected=at(row.version), now=timezone.now())
    row = fx_quotes.approve_quote(treasury.second, row.pk, expected=at(row.version), now=timezone.now())
    assert (row.is_usable, row.approved_by_id) == (True, treasury.second.pk)
    with pytest.raises(InvalidTransitionError):
        fx_quotes.approve_quote(treasury.third, row.pk, expected=at(row.version), now=timezone.now())


def test_a_rate_waits_when_it_is_distant_or_replaces_one_in_use(treasury: Treasury) -> None:
    today = local_day(timezone.now())
    treasury.quote(USD, KES, 100 * FX_RATE_SCALE, day=today - timedelta(days=2))
    near = treasury.quote(USD, KES, 105 * FX_RATE_SCALE, day=today - timedelta(days=1), approved=False)
    assert (near.needs_approval, near.prior_rate_scaled) == (False, 100 * FX_RATE_SCALE)
    distant = treasury.quote(USD, KES, 111 * FX_RATE_SCALE, day=today, approved=False)
    assert distant.needs_approval
    # A rate that waits is not what the next one is compared with.
    replacing = treasury.quote(USD, KES, 105 * FX_RATE_SCALE, day=today - timedelta(days=1), approved=False)
    assert (replacing.needs_approval, replacing.prior_quote_id) == (True, near.pk)


def test_of_two_rates_for_one_day_the_one_that_came_into_use_last_counts(treasury: Treasury) -> None:
    today = local_day(timezone.now())
    treasury.quote(USD, KES, RATE, day=today - timedelta(days=1))
    waited = treasury.quote(USD, KES, 2 * RATE, day=today, approved=False)
    treasury.quote(USD, KES, RATE + 1, day=today, approved=False)

    def used() -> tuple[int | None, int | None]:
        with rls_transaction(SYSTEM_CONTEXT):
            row = latest_quote(USD, KES)
            return QuotedRates().rate(USD, today), row.rate_scaled if row else None

    assert used() == (RATE + 1, RATE + 1)
    fx_quotes.approve_quote(treasury.second, waited.pk, expected=at(waited.version), now=timezone.now())
    assert used() == (2 * RATE, 2 * RATE)
    assert treasury.quote(USD, KES, RATE, day=today, approved=False).prior_quote_id == waited.pk


@pytest.mark.parametrize("step", [104, 96], ids=["up", "down"])
def test_small_steps_on_many_days_do_not_add_up_past_the_second_person(treasury: Treasury, step: int) -> None:
    today = local_day(timezone.now())
    treasury.quote(USD, KES, RATE, day=today - timedelta(days=5))
    used, waits = RATE, []
    for days in (4, 3, 2, 1):
        row = treasury.quote(USD, KES, used * step // 100, day=today - timedelta(days=days), approved=False)
        waits.append(row.needs_approval)
        used = row.rate_scaled if row.is_usable else used
    assert waits == [False, True, True, True]
    # Once a second person has approved a new level, the next small step starts from there.
    agreed = treasury.quote(USD, KES, used * step // 100, day=today - timedelta(days=1)).rate_scaled
    assert not treasury.quote(USD, KES, agreed * step // 100, day=today, approved=False).needs_approval


def test_a_rate_is_not_recorded_before_its_day_or_between_one_currency(treasury: Treasury) -> None:
    tomorrow = local_day(timezone.now()) + timedelta(days=1)
    with pytest.raises(ValidationError):
        treasury.quote(USD, KES, RATE, day=tomorrow)
    with pytest.raises(ValidationError):
        treasury.quote(USD, USD, RATE)


def test_money_is_valued_at_a_rate_no_more_than_three_days_old(treasury: Treasury) -> None:
    today = local_day(timezone.now())
    treasury.quote(USD, KES, RATE, day=today - timedelta(days=5))

    def worth(day: date) -> int | None:
        with rls_transaction(SYSTEM_CONTEXT):
            return QuotedRates().rate(USD, day)

    assert [worth(today - timedelta(days=days)) for days in (6, 5, 2, 1, 0)] == [None, RATE, RATE, None, None]
    treasury.quote(USD, KES, 2 * RATE, day=today, approved=False)
    assert worth(today) is None


# --- Settling -------------------------------------------------------------------------------------


def test_a_settled_wire_moves_both_pools_and_posts_one_entry(treasury: Treasury, dollars: FundPool) -> None:
    quote = treasury.quote(USD, KES, RATE)
    row = treasury.started(
        dollars,
        treasury.pool,
        quote,
        1_000_000,
        source_wire_fee_minor=2_500,
        intermediary_fee_minor=1_500,
        dest_receiving_fee_minor=50_000,
    )
    assert (row.net_converted_minor, row.gross_dest_minor, row.settled_dest_minor) == (
        996_000,
        128_982_000,
        128_932_000,
    )
    treasury.agreed(row)
    assert (balance_matches(dollars), balance_matches(treasury.pool)) == (1_000_000, 0)
    row = treasury.settle(row)
    assert row.status == FxTransferStatus.SETTLED
    assert (balance_matches(dollars), balance_matches(treasury.pool)) == (0, 128_932_000)
    with rls_transaction(SYSTEM_CONTEXT):
        batch = JournalBatch.objects.get(fx_transfer=row)
        entry = [
            (line.account.code, line.debit_minor, line.credit_minor, line.facts().functional_minor)
            for line in batch.lines.select_related("account").order_by("position")
        ]
        groups = set(FundMovement.objects.filter(fx_transfer=row).values_list("transfer_group_id", flat=True))
    assert batch.source_kind == "FX_CONVERSION"
    assert len(groups) == 1
    assert entry == [
        ("1010-USD", 0, 1_000_000, 129_500_000),
        ("5810", 2_500, 0, 323_750),
        ("5810", 1_500, 0, 194_250),
        ("1095-USD", 996_000, 0, 128_982_000),
        ("1095-KES", 0, 128_982_000, 128_982_000),
        ("5810", 50_000, 0, 50_000),
        ("1020-KES", 128_932_000, 0, 128_932_000),
    ]
    whole = (128_932_000, 995_614, 128_932_000)
    assert lots_of(treasury.pool) == [("USD", whole, whole)]
    assert lots_of(dollars) == [("USD", (1_000_000, 1_000_000, 129_500_000), (0, 0, 0))]


def test_payments_carry_the_whole_cost_out_of_a_wire(treasury: Treasury, dollars: FundPool) -> None:
    treasury.settle(treasury.agreed(treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 9_999)))
    held = fresh(treasury.pool).balance_minor
    legs = [treasury.spend(amount) for amount in (1, 60_000, 7, 777_777)]
    legs.append(treasury.spend(held - 1 - 60_000 - 7 - 777_777))
    assert balance_matches(treasury.pool) == 0
    with rls_transaction(SYSTEM_CONTEXT):
        totals = FXLotConsumption.objects.filter(movement__in=legs).aggregate(
            origin=Sum("origin_basis_minor"), functional=Sum("functional_kes_minor")
        )
    assert (totals["origin"], totals["functional"]) == (9_999, held)
    assert cost_of(legs[0]) == [("USD", 1, 0, 1)]


def test_the_oldest_money_is_spent_first(treasury: Treasury, dollars: FundPool) -> None:
    treasury.fund(50_000)
    treasury.settle(treasury.agreed(treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000)))
    assert cost_of(treasury.spend(114_750)) == [("KES", 50_000, 50_000, 50_000), ("USD", 64_750, 500, 64_750)]
    assert [left for _, _, left in lots_of(treasury.pool)] == [(0, 0, 0), (64_750, 500, 64_750)]


def test_a_payment_uses_up_many_lots_in_as_many_statements_as_few(
    treasury: Treasury, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = []
    for receipts in (2, 6):
        for _ in range(receipts):
            treasury.fund(10)
        with CaptureQueriesContext(connection) as statements:
            legs = cost_of(treasury.spend(receipts * 10 - 5))
        sent.append(sum("finance_fxlot" in one["sql"] for one in statements.captured_queries))
        assert [lot_minor for _, lot_minor, _, _ in legs] == [*[10] * (receipts - 1), 5]
        treasury.spend(5)
    assert sent[0] == sent[1]
    monkeypatch.setattr(lots, "MAX_LOTS_PER_PAYMENT", 2)
    for _ in range(3):
        treasury.fund(10)
    with pytest.raises(ConflictError, match="in two or more parts"):
        treasury.spend(21)
    treasury.spend(20)
    assert balance_matches(treasury.pool) == 10


def test_a_wire_that_would_use_up_too_many_lots_says_to_start_smaller_ones(
    treasury: Treasury, dollars: FundPool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lots, "MAX_LOTS_PER_PAYMENT", 1)
    treasury.fund(10, dollars)
    row = treasury.agreed(treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000_005))
    with pytest.raises(ConflictError, match="Cancel this transfer and start two or more smaller ones"):
        treasury.settle(row)


@contextmanager
def before_costs_were_kept(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Money can move without lots here, as it did in a database that has yet to be upgraded."""
    checks = [("finance_fundpool", "finance_pool_traces_its_lots"), (MOVEMENTS, "finance_movement_traces_its_lots")]

    def switch(state: str) -> None:
        with connection.cursor() as cursor:
            cursor.execute("RESET ROLE")
            for table, trigger in checks:
                cursor.execute(f"ALTER TABLE {table} {state} TRIGGER {trigger}")
            cursor.execute(f"SET LOCAL ROLE {PROBE_ROLE}")

    switch("DISABLE")
    with monkeypatch.context() as earlier:
        for change in ("add", "draw"):
            earlier.setattr(lots, change, lambda *_, **__: None)
        yield
    switch("ENABLE")


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_money_held_before_costs_were_kept_becomes_the_first_lot(
    treasury: Treasury, monkeypatch: pytest.MonkeyPatch
) -> None:
    with before_costs_were_kept(monkeypatch):
        treasury.fund(80_000)
    assert lots_of(treasury.pool) == []
    treasury.fund(5_000)
    assert cost_of(treasury.spend(81_000)) == [("KES", 80_000, 80_000, 80_000), ("KES", 1_000, 1_000, 1_000)]
    assert balance_matches(treasury.pool) == 4_000


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_a_payment_made_before_costs_were_kept_never_takes_from_lots(
    treasury: Treasury, monkeypatch: pytest.MonkeyPatch
) -> None:
    with before_costs_were_kept(monkeypatch):
        treasury.fund(120)
        old = treasury.spend(40)
    treasury.fund(5)
    assert [left for _, _, (left, _, _) in lots_of(treasury.pool)] == [80, 5]

    def take() -> None:
        with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")
            lots.draw(old)
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    with pytest.raises(DatabaseError, match="a pool holds what is left of its lots"):
        take()


def test_a_wire_between_two_foreign_currencies_is_valued_by_a_third_rate(treasury: Treasury, dollars: FundPool) -> None:
    euros = new_pool(treasury.keeper, EUR)
    quote = treasury.quote(USD, EUR, 90_000_000)
    with pytest.raises(RateMissingError):
        treasury.started(dollars, euros, quote, 10_000)
    seen = treasury.quote(USD, KES, RATE, day=local_day(timezone.now()) - timedelta(days=1))
    shillings = treasury.quote(USD, KES, RATE)
    with pytest.raises(ConflictError, match="newer exchange rate"):
        treasury.started(dollars, euros, quote, 10_000, valued_by=seen)
    with pytest.raises(ValidationError, match="one rate only"):
        treasury.started(dollars, treasury.pool, shillings, 10_000, valued_by=shillings)
    row = treasury.settle(treasury.agreed(treasury.started(dollars, euros, quote, 10_000, valued_by=shillings)))
    assert (row.functional_rate_scaled, balance_matches(euros)) == (RATE, 9_000)
    assert lots_of(euros) == [("USD", (9_000, 10_000, 1_295_000), (9_000, 10_000, 1_295_000))]
    with rls_transaction(SYSTEM_CONTEXT):
        [euro_rate] = set(JournalLine.objects.filter(currency="EUR").values_list("fx_rate_scaled", flat=True))
    assert euro_rate == 14_388_888_889


# --- Who, and when --------------------------------------------------------------------------------


def test_whoever_starts_a_wire_neither_approves_nor_settles_it(treasury: Treasury, dollars: FundPool) -> None:
    row = treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000)
    now = timezone.now()
    with pytest.raises(PermissionDeniedError):
        fx_transfers.approve_fx_transfer(treasury.keeper, row.pk, expected=at(row.version), now=now)
    with pytest.raises(InvalidTransitionError):
        treasury.settle(row)
    treasury.agreed(row)
    with pytest.raises(PermissionDeniedError):
        treasury.settle(row, by=treasury.keeper)
    assert treasury.settle(row, by=treasury.second).settled_by_id == treasury.second.pk
    with pytest.raises(InvalidTransitionError):
        treasury.settle(row)


def test_a_pool_that_waits_for_a_wire_is_not_archived(treasury: Treasury, dollars: FundPool) -> None:
    empty = treasury.pool
    row = treasury.started(dollars, empty, treasury.quote(USD, KES, RATE), 1_000)
    now = timezone.now()
    with pytest.raises(ConflictError, match="on its way"):
        pools.archive_pool(treasury.keeper, empty.pk, REASON, expected=at(empty.version), now=now)
    fx_transfers.cancel_fx_transfer(treasury.keeper, row.pk, REASON, expected=at(row.version), now=now)
    pools.archive_pool(treasury.keeper, empty.pk, REASON, expected=at(empty.version), now=now)
    assert fresh(empty).archived_at is not None


def test_a_wire_uses_the_rate_in_use_and_no_other(treasury: Treasury, dollars: FundPool) -> None:
    waiting = treasury.quote(USD, KES, RATE, approved=False)
    with pytest.raises(QuoteNotApprovedError):
        treasury.started(dollars, treasury.pool, waiting, 1_000)
    today = local_day(timezone.now())
    old = treasury.quote(USD, KES, RATE, day=today - timedelta(days=4))
    with pytest.raises(QuoteExpiredError):
        treasury.started(dollars, treasury.pool, old, 1_000)
    earlier = treasury.quote(USD, KES, RATE, day=today - timedelta(days=1))
    treasury.quote(USD, KES, RATE + 1, day=today)
    with pytest.raises(ConflictError, match="newer exchange rate"):
        treasury.started(dollars, treasury.pool, earlier, 1_000)
    with pytest.raises(ValidationError):
        treasury.started(dollars, treasury.pool, treasury.quote(KES, USD, 772_201), 1_000)


def test_a_wire_is_neither_approved_nor_settled_once_its_rate_is_too_old(treasury: Treasury, dollars: FundPool) -> None:
    row = treasury.agreed(treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000))
    now = timezone.now()
    late = now + timedelta(days=4)
    assert [exchange.get_transfer(treasury.keeper, row.pk, now=day).is_rate_current for day in (now, late)] == [
        True,
        False,
    ]
    unapproved = treasury.started(dollars, treasury.pool, row.rate_quote, 1_000)
    with pytest.raises(QuoteExpiredError):
        fx_transfers.approve_fx_transfer(treasury.second, unapproved.pk, expected=at(unapproved.version), now=late)
    assert fresh(unapproved).status == FxTransferStatus.INITIATED
    with pytest.raises(QuoteExpiredError):
        fx_transfers.settle_fx_transfer(treasury.third, row.pk, expected=at(row.version), now=late)
    row = fx_transfers.cancel_fx_transfer(
        treasury.keeper, row.pk, "The rate ran out", expected=at(row.version), now=timezone.now()
    )
    assert row.status == FxTransferStatus.CANCELLED
    with pytest.raises(InvalidTransitionError):
        treasury.settle(row)
    assert balance_matches(dollars) == 1_000_000


def test_a_corrected_rate_stops_the_approval_and_not_the_settlement(treasury: Treasury, dollars: FundPool) -> None:
    today = local_day(timezone.now())
    mistyped = RATE + 5 * FX_RATE_SCALE
    quote = treasury.quote(USD, KES, mistyped, day=today - timedelta(days=1))
    waiting, agreed = (treasury.started(dollars, treasury.pool, quote, 1_000) for _ in range(2))
    treasury.agreed(agreed)
    # Another day's rate, or the same rate again, corrects nothing.
    treasury.quote(USD, KES, mistyped, day=today - timedelta(days=1))
    later = treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, mistyped, day=today), 1_000)
    treasury.agreed(treasury.started(dollars, treasury.pool, later.rate_quote, 1_000))
    assert exchange.get_transfer(treasury.keeper, waiting.pk, now=timezone.now()).corrected == {}

    treasury.quote(USD, KES, RATE, day=today - timedelta(days=1))
    with pytest.raises(QuoteCorrectedError):
        treasury.agreed(waiting)
    treasury.agreed(later)
    assert exchange.get_transfer(treasury.keeper, agreed.pk, now=timezone.now()).corrected == {quote.pk: RATE}
    assert treasury.settle(agreed).status == FxTransferStatus.SETTLED


def test_a_corrected_rate_to_shillings_stops_the_approval_too(treasury: Treasury, dollars: FundPool) -> None:
    euros, shillings = new_pool(treasury.keeper, EUR), treasury.quote(USD, KES, RATE)
    row = treasury.started(dollars, euros, treasury.quote(USD, EUR, 90_000_000), 1_000, valued_by=shillings)
    treasury.quote(USD, KES, RATE + 1)
    with pytest.raises(QuoteCorrectedError):
        treasury.agreed(row)


def test_a_wire_larger_than_the_pool_moves_nothing(treasury: Treasury, dollars: FundPool) -> None:
    row = treasury.agreed(treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000_001))
    with pytest.raises(InsufficientFundsError):
        treasury.settle(row)
    assert fresh(row).status == FxTransferStatus.APPROVED
    assert (balance_matches(dollars), balance_matches(treasury.pool)) == (1_000_000, 0)
    assert count(FundMovement, fx_transfer=row) == 0


def test_both_pools_must_be_open_and_hold_different_currencies(treasury: Treasury, dollars: FundPool) -> None:
    quote = treasury.quote(USD, KES, RATE)
    with pytest.raises(ValidationError):
        treasury.started(dollars, new_pool(treasury.keeper, USD), quote, 1_000)
    with pytest.raises(ValidationError):
        treasury.started(dollars, dollars, quote, 1_000)


# --- Money that comes back ------------------------------------------------------------------------


def test_refunds_put_the_cost_back_to_the_last_cent(treasury: Treasury, dollars: FundPool) -> None:
    treasury.settle(treasury.agreed(treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000)))
    payment = treasury.spend(100_000)
    for amount in (1, 1, 33_333, 66_665):
        treasury.refund(payment, amount)
    assert lots_of(treasury.pool) == [("USD", (129_500, 1_000, 129_500), (129_500, 1_000, 129_500))]
    with pytest.raises(ConflictError, match="larger than what is left"):
        treasury.refund(payment, 1)
    with rls_transaction(SYSTEM_CONTEXT):
        first = FXLotRestoration.objects.order_by("recorded_at").first()
    assert first is not None
    assert (first.lot_minor, first.origin_basis_minor) == (1, 0)


def test_a_refund_of_a_few_cents_reopens_a_spent_lot_at_no_cost(treasury: Treasury, dollars: FundPool) -> None:
    treasury.settle(treasury.agreed(treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000)))
    payment = treasury.spend(129_500)
    treasury.refund(payment, 64)
    assert [left for _, _, left in lots_of(treasury.pool)] == [(64, 0, 64)]
    assert cost_of(treasury.spend(64)) == [("USD", 64, 0, 64)]
    treasury.refund(payment, 129_436)
    assert [left for _, _, left in lots_of(treasury.pool)] == [(129_436, 1_000, 129_436)]
