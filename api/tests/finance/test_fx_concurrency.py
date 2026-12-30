"""Wires and payments that arrive together. Every task has its own connection and one starting line."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from functools import partial

import pytest
from django.db import connection, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.finance.domain.fx import FX_RATE_SCALE
from apps.finance.domain.rules import local_day
from apps.finance.models import FundMovement, FXLot, FXLotConsumption, FXRateQuote
from apps.finance.services import fx_quotes, fx_transfers
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.finance.support import Treasury, at, balance_matches, count, new_pool, new_treasury
from tests.scholarships.support import run_together

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]
KES, USD = Currency.KES, Currency.USD
RATE = 129 * FX_RATE_SCALE + FX_RATE_SCALE // 2


@pytest.fixture
def treasury(transactional_db: None) -> Treasury:
    return new_treasury()


def test_of_rates_recorded_together_one_is_used_and_the_rest_wait(treasury: Treasury) -> None:
    now = timezone.now()
    today = local_day(now)
    treasury.quote(USD, KES, RATE, day=today - timedelta(days=1))
    details = fx_quotes.QuoteDetails(USD, KES, RATE + 1, today, "Central bank")
    outcomes = run_together([partial(fx_quotes.record_quote, treasury.keeper, details, now=now)] * 6)
    assert outcomes == ["ok"] * 6
    assert count(FXRateQuote, effective_date=today, needs_approval=False) == 1
    assert count(FXRateQuote, effective_date=today, needs_approval=True) == 5


def test_rates_of_one_pair_are_recorded_and_approved_in_turn(treasury: Treasury) -> None:
    now = timezone.now()
    first = treasury.quote(USD, KES, RATE, approved=False)
    other = treasury.quote(Currency.EUR, KES, RATE, approved=False)
    second = fx_quotes.QuoteDetails(USD, KES, RATE + 1, local_day(now), "Central bank")

    def soon(work: Callable[[], object]) -> None:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '500ms'")
            work()

    def approve(row: FXRateQuote) -> None:
        fx_quotes.approve_quote(treasury.second, row.pk, expected=at(row.version), now=now)

    record = partial(fx_quotes.record_quote, treasury.third, second, now=now)
    with transaction.atomic():
        fx_quotes.hold_pair(USD, KES)
        outcomes = run_together([partial(soon, partial(approve, first)), partial(soon, record)])
        assert outcomes == ["OperationalError"] * 2
        assert run_together([partial(soon, partial(approve, other))]) == ["ok"]
    assert run_together([partial(approve, first), record]) == ["ok"] * 2


def test_ten_people_settling_one_wire_settle_it_once(treasury: Treasury) -> None:
    dollars = new_pool(treasury.keeper, USD)
    treasury.fund(5_000, dollars)
    row = treasury.agreed(treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000))
    settle = partial(
        fx_transfers.settle_fx_transfer, treasury.third, row.pk, expected=at(row.version), now=timezone.now()
    )
    outcomes = run_together([settle] * 10)
    assert outcomes.count("ok") == 1, outcomes
    assert set(outcomes) <= {"ok", "InvalidTransitionError", "PreconditionFailedError"}, outcomes
    assert (balance_matches(dollars), balance_matches(treasury.pool)) == (4_000, 129_500)
    assert count(FundMovement, fx_transfer=row) == 2


def test_payments_from_one_pool_at_the_same_time_share_no_money(treasury: Treasury) -> None:
    for _ in range(12):
        treasury.fund(10)
    payments = [treasury.approved(amount=25) for _ in range(5)]
    outcomes = run_together([partial(treasury.pay, payment) for payment in payments])
    assert (outcomes.count("ok"), outcomes.count("InsufficientFundsError")) == (4, 1), outcomes
    assert balance_matches(treasury.pool) == 20
    with rls_transaction(SYSTEM_CONTEXT):
        drawn: dict[object, list[tuple[int, int]]] = {}
        rows = FXLotConsumption.objects.order_by("movement", "position")
        for movement, *draw in rows.values_list("movement", "position", "lot_minor"):
            drawn.setdefault(movement, []).append((draw[0], draw[1]))
        assert FXLot.objects.aggregate(left=Sum("remaining_lot_minor"))["left"] == 20
    assert len(drawn) == 4
    for draws in drawn.values():
        assert [position for position, _ in draws] == list(range(1, len(draws) + 1))
        assert sum(lot_minor for _, lot_minor in draws) == 25


def test_payments_and_wires_in_both_directions_never_deadlock_or_lose_cost(treasury: Treasury) -> None:
    dollars = new_pool(treasury.keeper, USD)
    treasury.fund(10_000, dollars)
    treasury.fund(1_295_000)
    there, back = treasury.quote(USD, KES, RATE), treasury.quote(KES, USD, 772_201)
    wires = [treasury.agreed(treasury.started(dollars, treasury.pool, there, 1_000)) for _ in range(4)]
    wires += [treasury.agreed(treasury.started(treasury.pool, dollars, back, 129_500)) for _ in range(4)]
    payments = [treasury.approved(amount=60_000) for _ in range(6)]
    outcomes = run_together([partial(treasury.settle, w) for w in wires] + [partial(treasury.pay, p) for p in payments])
    assert outcomes == ["ok"] * 14, outcomes
    with rls_transaction(SYSTEM_CONTEXT):
        for pool in (dollars, treasury.pool):
            held = balance_matches(pool)
            lots = FXLot.objects.filter(fund_pool=pool)
            sums = lots.aggregate(
                left=Sum("remaining_lot_minor"),
                origin=Sum("acquired_origin_basis_minor") - Sum("remaining_origin_basis_minor"),
                worth=Sum("acquired_functional_kes_minor") - Sum("remaining_functional_kes_minor"),
            )
            drawn = FXLotConsumption.objects.filter(lot__fund_pool=pool).aggregate(
                origin=Sum("origin_basis_minor"), worth=Sum("functional_kes_minor")
            )
            assert sums == {"left": held, **drawn}


def test_refunds_that_arrive_together_never_bring_back_more_than_was_paid(treasury: Treasury) -> None:
    treasury.fund(60_000)
    payment = treasury.spend(60_000)
    other = treasury.approved(amount=20_000)
    outcomes = run_together([partial(treasury.refund, payment, 25_000)] * 5)
    assert sorted(outcomes) == ["ConflictError"] * 3 + ["ok"] * 2
    assert balance_matches(treasury.pool) == 50_000
    row = treasury.returned(payment, 1_000)
    outcomes = run_together([partial(treasury.confirm, row)] * 6)
    assert outcomes.count("ok") == 1, outcomes
    assert set(outcomes) <= {"ok", "InvalidTransitionError", "PreconditionFailedError"}, outcomes
    assert balance_matches(treasury.pool) == 51_000
    assert run_together([partial(treasury.refund, payment, 9_000), partial(treasury.pay, other)]) == ["ok"] * 2
    assert balance_matches(treasury.pool) == 40_000
