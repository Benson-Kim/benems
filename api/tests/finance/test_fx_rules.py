"""Exchange, settlement and cost basis on their own, held to the same vectors as the browser's preview."""

from __future__ import annotations

import json
import random
import uuid
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from apps.finance.domain import fx
from apps.finance.domain.errors import InsufficientFundsError
from apps.finance.domain.fx import Basis, OpenConsumption, OpenLot
from apps.finance.domain.rules import MAX_MINOR
from apps.platform.domain.errors import ConflictError, DomainError
from apps.platform.domain.money import Currency

VECTORS = json.loads((Path(fx.__file__).parent / "fixtures" / "fx_ledger_vectors.json").read_text(encoding="utf-8"))
EMPTY = Basis(0, 0, 0)


def cases(group: str) -> pytest.MarkDecorator:
    return pytest.mark.parametrize("case", VECTORS[group], ids=lambda case: case["name"])


def basis(row: dict[str, str]) -> Basis:
    return Basis(int(row["lot"]), int(row["origin"]), int(row["functional"]))


def outcome[T](action: Callable[[], T]) -> T | None:
    try:
        return action()
    except DomainError:
        return None


def test_there_are_enough_shared_vectors() -> None:
    assert sum(len(group) for group in VECTORS.values()) >= 30


@cases("rounding")
def test_a_half_rounds_to_the_even_number(case: dict[str, str]) -> None:
    assert fx.round_ratio_half_even(int(case["numerator"]), int(case["denominator"])) == int(case["expected"])


@cases("settlements")
def test_a_wire_splits_into_legs_that_balance(case: dict[str, Any]) -> None:
    given = case["source_functional_rate"]
    result = outcome(
        lambda: fx.compute_fx_settlement(
            source=Currency(case["source"]),
            dest=Currency(case["dest"]),
            source_debited_minor=int(case["source_debited"]),
            source_wire_fee_minor=int(case["source_wire_fee"]),
            intermediary_fee_minor=int(case["intermediary_fee"]),
            dest_receiving_fee_minor=int(case["dest_receiving_fee"]),
            rate_scaled=int(case["rate"]),
            source_functional_rate_scaled=None if given is None else int(given),
        )
    )
    expected = case["expected"]
    if expected is None:
        assert result is None
        return
    assert result is not None
    assert (result.net_converted_minor, result.gross_dest_minor, result.settled_dest_minor) == (
        int(expected["net_converted"]),
        int(expected["gross_dest"]),
        int(expected["settled_dest"]),
    )
    assert result.lot_basis == basis(expected["lot_basis"])
    assert all(leg.functional_minor == leg.amount_minor for leg in result.legs if leg.currency == Currency.KES)
    assert [
        {
            "account": leg.account_code,
            "currency": leg.currency.value,
            "side": leg.side.value,
            "amount": str(leg.amount_minor),
            "functional": str(leg.functional_minor),
        }
        for leg in result.legs
    ] == expected["legs"]


def _held(case: dict[str, Any]) -> list[tuple[str, uuid.UUID, Basis]]:
    return [(row["id"], uuid.uuid5(uuid.NAMESPACE_OID, row["id"]), basis(row)) for row in case["held"]]


@cases("draws")
def test_a_payment_takes_the_oldest_lots_first(case: dict[str, Any]) -> None:
    held = _held(case)
    names = {key: name for name, key, _ in held}
    lots = [OpenLot(key, remaining) for _, key, remaining in held]
    draws = outcome(lambda: fx.allocate_fifo_lot_draws(lots, int(case["amount"])))
    found = draws and [(names[one.lot_id], one.taken, one.left) for one in draws]
    expected = case["expected"]
    assert found == (expected and [(row["id"], basis(row["taken"]), basis(row["left"])) for row in expected])


@cases("restorations")
def test_a_refund_undoes_the_last_draw_first(case: dict[str, Any]) -> None:
    held = _held(case)
    names = {key: name for name, key, _ in held}
    consumed = [OpenConsumption(key, key, remaining) for _, key, remaining in held]
    restored = outcome(lambda: fx.allocate_telescoping_restoration(consumed, int(case["amount"])))
    found = restored and [(names[one.consumption_id], one.restored, one.left) for one in restored]
    expected = case["expected"]
    assert found == (expected and [(row["id"], basis(row["taken"]), basis(row["left"])) for row in expected])


@cases("second_person")
def test_a_rate_far_from_the_last_one_needs_a_second_person(case: dict[str, Any]) -> None:
    prior = None if case["prior"] is None else int(case["prior"])
    assert fx.needs_second_person(prior, int(case["rate"])) is case["expected"]


@cases("quote_age")
def test_a_quote_serves_for_three_days(case: dict[str, Any]) -> None:
    days = date.fromisoformat(case["effective_date"]), date.fromisoformat(case["on"])
    assert fx.quote_is_current(*days) is case["expected"]


def test_more_than_the_lots_hold_is_a_shortage_of_funds() -> None:
    with pytest.raises(InsufficientFundsError):
        fx.allocate_fifo_lot_draws([OpenLot(uuid.uuid4(), Basis(5, 5, 5))], 6)
    with pytest.raises(ConflictError):
        fx.allocate_telescoping_restoration([OpenConsumption(uuid.uuid4(), uuid.uuid4(), Basis(5, 5, 5))], 6)


def _new_lot(random_: random.Random) -> Basis:
    """Ordinary sums, sums of a few cents where one unit of basis covers many, and the largest there are."""
    size = random_.choice([(1, 40), (1, 5_000_000), (MAX_MINOR - 1_000, MAX_MINOR)])
    lot = random_.randint(*size)
    return Basis(lot, max(1, lot // random_.randint(1, 140)), max(1, min(MAX_MINOR, lot * random_.randint(1, 3) // 2)))


@pytest.mark.parametrize("seed", range(5))
def test_no_basis_is_lost_or_made_over_a_thousand_steps(seed: int) -> None:
    random_ = random.Random(seed)  # noqa: S311
    minted: dict[uuid.UUID, Basis] = {}
    lots: dict[uuid.UUID, Basis] = {}
    consumed: dict[uuid.UUID, tuple[uuid.UUID, Basis]] = {}
    payments: list[list[uuid.UUID]] = []

    def pay(amount: int) -> None:
        payment = []
        for draw in fx.allocate_fifo_lot_draws([OpenLot(key, left) for key, left in lots.items()], amount):
            key = uuid.UUID(int=random_.getrandbits(128))
            lots[draw.lot_id] = draw.left
            consumed[key] = (draw.lot_id, draw.taken)
            payment.append(key)
        payments.append(payment)

    def refund(payment: list[uuid.UUID], amount: int) -> None:
        open_draws = [OpenConsumption(key, *consumed[key]) for key in payment]
        for one in fx.allocate_telescoping_restoration(open_draws, amount):
            lots[one.lot_id] = lots[one.lot_id].plus(one.restored)
            consumed[one.consumption_id] = (one.lot_id, one.left)

    def nothing_drifted() -> None:
        totals = dict(lots)
        for lot_id, still_out in consumed.values():
            totals[lot_id] = totals[lot_id].plus(still_out)
        assert totals == minted

    done = {"mint": 0, "pay": 0, "refund": 0}
    for _ in range(1_000):
        held = sum(left.lot_minor for left in lots.values())
        refundable = [p for p in payments if any(consumed[key][1].lot_minor for key in p)]
        step = random_.choice(["mint", "pay", "pay", "pay", "refund", "refund", "refund"])
        if step == "mint" or (step == "pay" and not held) or (step == "refund" and not refundable):
            key = uuid.UUID(int=random_.getrandbits(128))
            minted[key] = lots[key] = _new_lot(random_)
            done["mint"] += 1
        elif step == "pay":
            pay(random_.choice([1, held, random_.randint(1, held), random_.randint(1, min(held, 50))]))
            done["pay"] += 1
        else:
            payment = random_.choice(refundable)
            left = sum(consumed[key][1].lot_minor for key in payment)
            refund(payment, random_.choice([1, left, random_.randint(1, left), random_.randint(1, min(left, 5))]))
            done["refund"] += 1
        nothing_drifted()
    assert min(done.values()) > 50

    remaining = sum(left.lot_minor for left in lots.values())
    if remaining:
        pay(remaining)
    nothing_drifted()
    assert set(lots.values()) == {EMPTY}


def test_a_refund_can_bring_money_back_without_any_basis() -> None:
    """The first payment was too small to carry the lot's only unit of basis, and the second used the lot up."""
    lot = OpenLot(uuid.uuid4(), Basis(100, 1, 100))
    [first] = fx.allocate_fifo_lot_draws([lot], 50)
    [second] = fx.allocate_fifo_lot_draws([OpenLot(lot.lot_id, first.left)], 50)
    assert (first.taken.origin_minor, second.taken.origin_minor, second.left) == (0, 1, EMPTY)
    [back] = fx.allocate_telescoping_restoration([OpenConsumption(uuid.uuid4(), lot.lot_id, first.taken)], 50)
    assert second.left.plus(back.restored) == Basis(50, 0, 50)
