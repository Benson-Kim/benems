"""Payments that leave the bank account at what the money cost, and money that comes back from them."""

from __future__ import annotations

import random
from typing import Any

import pytest
from django.db import DatabaseError
from django.utils import timezone

from apps.finance.domain import posting
from apps.finance.domain.fx import FX_RATE_SCALE
from apps.finance.models import FundMovement, FundPool, FXLot, JournalBatch, JournalLine, MissionAllocation
from apps.finance.services import pools
from apps.finance.services.refunds import REFUNDABLE
from apps.identity.domain.roles import Role
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.finance.support import (
    REASON,
    FixedRates,
    Treasury,
    across,
    at,
    balance_matches,
    fresh,
    new_pool,
)
from tests.finance.test_fx_api import ok, read, refused, send, signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
KES, USD, EUR = Currency.KES, Currency.USD, Currency.EUR
BANK, HELD, HELD_KES = "1010-USD", "1095-USD", "1095-KES"
GAINS, LOSSES = "4410", "5795"
Side = tuple[str, int, int, int]


@pytest.fixture
def dollars(treasury: Treasury) -> FundPool:
    """Ten thousand cents that were worth 129.50 shillings a dollar when they came."""
    pool = new_pool(treasury.keeper, USD)
    treasury.fund(10_000, pool)
    return pool


@pytest.fixture
def worth(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Changes what a dollar is worth on the day, in cents of a shilling."""

    def change(cents: int) -> None:
        monkeypatch.setitem(FixedRates.WORTH, USD, cents * FX_RATE_SCALE // 100)

    return change


def entry_of(movement: FundMovement) -> list[Side]:
    """Account, debit, credit and worth in shillings, less than zero for a credit."""
    with rls_transaction(SYSTEM_CONTEXT):
        lines = JournalLine.objects.filter(batch__source_movement=movement).select_related("account")
        return [
            (
                line.account.code,
                line.debit_minor,
                line.credit_minor,
                line.functional_debit_minor - line.functional_credit_minor,
            )
            for line in lines.order_by("position")
        ]


def standing() -> dict[tuple[str, str], tuple[int, int]]:
    """What each account holds, in its own currency and in shillings."""
    totals: dict[tuple[str, str], tuple[int, int]] = {}
    with rls_transaction(SYSTEM_CONTEXT):
        for line in JournalLine.objects.select_related("account"):
            own, shillings = totals.get((line.account.code, line.currency), (0, 0))
            totals[line.account.code, line.currency] = (
                own + line.debit_minor - line.credit_minor,
                shillings + line.functional_debit_minor - line.functional_credit_minor,
            )
    return {key: amounts for key, amounts in totals.items() if amounts != (0, 0)}


def positions_cancel_out() -> bool:
    held = standing()
    dollars, in_dollars = held.get((HELD, "USD"), (0, 0))
    return dollars == 0 and in_dollars + held.get((HELD_KES, "KES"), (0, 0))[1] == 0


def cost_held(pool: FundPool) -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        return sum(FXLot.objects.filter(fund_pool=pool).values_list("remaining_functional_kes_minor", flat=True))


def last_refund() -> FundMovement:
    with rls_transaction(SYSTEM_CONTEXT):
        return FundMovement.objects.filter(kind="POOL_REFUND").latest("recorded_at")


def withdrawn(treasury: Treasury, amount: int) -> FundMovement:
    row = treasury.execute(treasury.granted(amount))
    with rls_transaction(SYSTEM_CONTEXT):
        return FundMovement.objects.get(withdrawal=row)


# --- Gains and losses -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cents", "difference"),
    [
        (13_500, [(HELD_KES, 22_000, 0, 22_000), (GAINS, 0, 22_000, -22_000)]),
        (12_000, [(LOSSES, 38_000, 0, 38_000), (HELD_KES, 0, 38_000, -38_000)]),
    ],
    ids=["gain", "loss"],
)
def test_a_payment_leaves_the_bank_at_cost_and_counts_the_difference(
    treasury: Treasury, dollars: FundPool, worth: Any, cents: int, difference: list[Side]
) -> None:
    worth(cents)
    spent = 4_000 * cents // 100
    assert entry_of(treasury.spend(4_000, dollars)) == [
        ("5120", 4_000, 0, spent),
        (BANK, 0, 4_000, -518_000),
        (HELD, 4_000, 0, 518_000),
        (HELD, 0, 4_000, -spent),
        *difference,
    ]
    assert standing()[BANK, "USD"] == (6_000, cost_held(dollars)) == (6_000, 777_000)
    assert positions_cancel_out()


def test_money_that_is_worth_what_it_cost_has_no_difference(treasury: Treasury, dollars: FundPool) -> None:
    assert entry_of(treasury.spend(4_000, dollars)) == [("5120", 4_000, 0, 518_000), (BANK, 0, 4_000, -518_000)]
    treasury.fund(500)
    assert entry_of(treasury.spend(500)) == [("5120", 500, 0, 500), ("1020-KES", 0, 500, -500)]


def test_a_wire_out_of_dollars_that_gained_counts_the_gain(treasury: Treasury, dollars: FundPool) -> None:
    quote = treasury.quote(USD, KES, 135 * FX_RATE_SCALE)
    treasury.settle(treasury.agreed(treasury.started(dollars, treasury.pool, quote, 10_000)))
    held = standing()
    assert (BANK, "USD") not in held
    assert held[GAINS, "KES"] == (-55_000, -55_000)
    assert held["1020-KES", "KES"] == (1_350_000, 1_350_000)
    assert cost_held(treasury.pool) == 1_350_000


def test_the_bank_always_holds_what_its_lots_cost(treasury: Treasury, dollars: FundPool, worth: Any) -> None:
    chosen = random.Random(20_261_230)  # noqa: S311
    payments: list[tuple[FundMovement, int]] = []
    for _ in range(12):
        worth(chosen.randint(9_000, 17_000))
        treasury.fund(chosen.randint(1, 900), dollars)
        amount = chosen.randint(1, 700)
        payments.append((treasury.spend(amount, dollars), amount))
        payment, left = payments.pop(chosen.randrange(len(payments)))
        back = chosen.randint(1, left)
        treasury.refund(payment, back)
        if left > back:
            payments.append((payment, left - back))
        held = standing()
        assert held[BANK, "USD"] == (balance_matches(dollars), cost_held(dollars))
        assert positions_cancel_out()


# --- Refunds --------------------------------------------------------------------------------------


@pytest.mark.parametrize("parts", [(4_000,), (1, 1_333, 2_666), (3_999, 1)])
@pytest.mark.parametrize("cents", [13_517, 11_903])
def test_a_full_refund_leaves_every_account_as_it_stood_before(
    treasury: Treasury, dollars: FundPool, worth: Any, parts: tuple[int, ...], cents: int
) -> None:
    before = standing()
    worth(cents)
    payment = treasury.spend(4_000, dollars)
    worth(9_000)
    for part in parts:
        treasury.refund(payment, part)
    assert standing() == before
    assert (balance_matches(dollars), cost_held(dollars)) == (10_000, 1_295_000)


def test_a_part_that_comes_back_is_counted_at_the_figures_of_the_payment(
    treasury: Treasury, dollars: FundPool, worth: Any
) -> None:
    worth(13_500)
    payment = treasury.spend(4_000, dollars)
    worth(20_000)
    treasury.refund(payment, 1_000)
    assert entry_of(last_refund()) == [
        (BANK, 1_000, 0, 129_500),
        ("5120", 0, 1_000, -135_000),
        (HELD, 1_000, 0, 135_000),
        (HELD, 0, 1_000, -129_500),
        (GAINS, 5_500, 0, 5_500),
        (HELD_KES, 0, 5_500, -5_500),
    ]


def test_money_back_from_a_withdrawal_returns_to_the_pool_only(treasury: Treasury) -> None:
    treasury.fund(90_000)
    payment = withdrawn(treasury, 60_000)
    treasury.refund(payment, 25_000)
    back = last_refund()
    assert (back.withdrawal_id, back.refunds_id, back.delta_minor) == (payment.withdrawal_id, payment.pk, 25_000)
    assert entry_of(back) == [("1020-KES", 25_000, 0, 25_000), ("5820", 0, 25_000, -25_000)]
    assert balance_matches(treasury.pool) == 55_000
    with rls_transaction(SYSTEM_CONTEXT):
        assert FundMovement.objects.filter(transfer_group_id=back.transfer_group_id).count() == 1
        assert JournalBatch.objects.get(source_movement=back).description == f"Refund to {treasury.pool.code}"


def test_a_refund_of_an_allocation_leaves_its_event_as_well(treasury: Treasury) -> None:
    treasury.fund(60_000)
    payment = treasury.spend(60_000)
    treasury.refund(payment, 20_000)
    with rls_transaction(SYSTEM_CONTEXT):
        legs = FundMovement.objects.filter(transfer_group_id=last_refund().transfer_group_id)
        assert {(leg.kind, leg.delta_minor, leg.event_id, leg.fund_pool_id) for leg in legs} == {
            ("POOL_REFUND", 20_000, None, treasury.pool.pk),
            ("ALLOCATION_REFUND", -20_000, treasury.event.pk, None),
        }
        assert MissionAllocation.objects.get(pk=payment.allocation_id).status == "DISBURSED"


def test_no_more_comes_back_than_was_paid(treasury: Treasury) -> None:
    treasury.fund(60_000)
    payment = treasury.spend(60_000)
    for amount in (0, -5):
        with pytest.raises(ValidationError):
            treasury.refund(payment, amount)
    with pytest.raises(ConflictError, match="larger than what is left"):
        treasury.refund(payment, 60_001)
    treasury.refund(payment, 59_999)
    with pytest.raises(ConflictError, match="larger than what is left"):
        treasury.refund(payment, 2)
    treasury.refund(payment, 1)
    with pytest.raises(ConflictError, match="has come back already"):
        treasury.refund(payment, 1)
    assert balance_matches(treasury.pool) == 60_000


def test_only_a_payment_of_this_pool_can_come_back(treasury: Treasury, dollars: FundPool) -> None:
    quote = treasury.quote(USD, KES, 135 * FX_RATE_SCALE)
    treasury.settle(treasury.agreed(treasury.started(dollars, treasury.pool, quote, 5_000)))
    payment = treasury.spend(60_000)
    treasury.refund(payment, 100)
    with rls_transaction(SYSTEM_CONTEXT):
        others = list(FundMovement.objects.filter(fund_pool__isnull=False).exclude(kind__in=REFUNDABLE))
        on_event = FundMovement.objects.get(kind="ALLOCATION_DISBURSEMENT")
    assert {one.kind for one in others} == {"POOL_DEPOSIT", "FX_TRANSFER_OUT", "FX_TRANSFER_IN", "POOL_REFUND"}
    for one in others:
        with pytest.raises(ConflictError, match="Only a paid withdrawal or allocation"):
            treasury.refund(one, 1)
    for one in (on_event, payment):
        one.fund_pool_id = dollars.pk
        with pytest.raises(NotFoundError):
            treasury.refund(one, 1)


def test_an_archived_pool_takes_no_money_back(treasury: Treasury) -> None:
    treasury.fund(60_000)
    payment = treasury.spend(60_000)
    pool = fresh(treasury.pool)
    pools.archive_pool(treasury.keeper, pool.pk, REASON, expected=at(pool.version), now=timezone.now())
    with pytest.raises(ConflictError, match="is archived"):
        treasury.refund(payment, 1)


def test_only_treasury_staff_take_money_back(treasury: Treasury) -> None:
    treasury.fund(60_000)
    payment = treasury.spend(60_000)
    for person in (treasury.drafter, treasury.approver, across(Role.FINANCE_OFFICER)):
        with pytest.raises(PermissionDeniedError):
            treasury.refund(payment, 1, by=person)


def test_a_refund_is_shown_with_the_payment_and_on_its_event(treasury: Treasury) -> None:
    treasury.fund(60_000)
    payment = treasury.spend(60_000)
    keeper, path = signed_in(treasury.keeper), f"pools/{treasury.pool.pk}/movements"
    [paid, deposit] = read(keeper, path)["items"]
    assert (paid["refundable_minor"], paid["refunds_id"], deposit["refundable_minor"]) == (60_000, None, 0)
    body = {"amount_minor": 20_000, "reference": "Unused supplies"}
    pool = ok(send(keeper, f"{path}/{payment.pk}/refunds", body), 201)
    assert (pool["id"], pool["balance_minor"]) == (str(treasury.pool.pk), 20_000)
    refused(send(keeper, f"{path}/{payment.pk}/refunds", {"amount_minor": 40_001}), 409, "conflict")
    [back, paid, _] = read(keeper, path)["items"]
    assert (back["kind"], back["refunds_id"], back["refundable_minor"]) == ("POOL_REFUND", paid["id"], 0)
    assert back["cost_basis"] == [
        {"origin_currency": "KES", "origin_basis_minor": 20_000, "functional_kes_minor": 20_000}
    ]
    assert (paid["refundable_minor"], back["reference"]) == (40_000, "Unused supplies")
    drafter, event = signed_in(treasury.drafter), f"events/{treasury.event.pk}"
    [returned, spent] = read(drafter, f"{event}/movements")["items"]
    assert (returned["kind"], returned["delta_minor"], returned["refunds_id"]) == (
        "ALLOCATION_REFUND",
        -20_000,
        spent["id"],
    )
    [row] = read(drafter, f"{event}/allocations")["items"]
    assert (row["status"], row["amount_minor"], row["refunded_minor"]) == ("DISBURSED", 60_000, 20_000)
    stale = signed_in(treasury.keeper, step_up=False)
    assert send(stale, f"{path}/{payment.pk}/refunds", {"amount_minor": 1}).status_code == 403


# --- What the database refuses --------------------------------------------------------------------


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
@pytest.mark.parametrize(
    ("wrong", "match"),
    [
        ({"kind": "POOL_DEPOSIT", "allocation": None, "refunds": None}, "goes back into the lots its payment"),
        ({"allocation": None, "withdrawal": True}, "each the other way round"),
        ({"recorded_twice": True}, "each the other way round"),
    ],
    ids=["as a deposit", "of another payment", "twice in one group"],
)
def test_a_refund_has_the_shape_of_its_payment(
    treasury: Treasury, monkeypatch: pytest.MonkeyPatch, wrong: dict[str, Any], match: str
) -> None:
    treasury.fund(90_000)
    other = withdrawn(treasury, 5_000)
    payment = treasury.spend(60_000)
    create = FundMovement.objects.create

    def write(**values: Any) -> FundMovement:
        change = dict(wrong)
        if values["kind"] == "POOL_REFUND":
            if change.pop("recorded_twice", False):
                values["refunds"] = other
                values |= {"allocation_id": None, "withdrawal_id": other.withdrawal_id}
            if change.pop("withdrawal", False):
                values["withdrawal_id"] = other.withdrawal_id
            if "allocation" in change:
                change["allocation_id"] = change.pop("allocation")
            values |= change
        return create(**values)

    monkeypatch.setattr(FundMovement.objects, "create", write)
    with pytest.raises(DatabaseError, match=match):
        treasury.refund(payment, 10)


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
@pytest.mark.parametrize("move", ["payment", "refund"])
def test_money_moves_in_the_bank_at_the_cost_of_its_lots(
    treasury: Treasury, dollars: FundPool, worth: Any, monkeypatch: pytest.MonkeyPatch, move: str
) -> None:
    worth(13_500)
    payment = treasury.spend(1_000, dollars)
    row = treasury.approved(amount=1_000, currency=USD)
    booked = posting.booked_cost
    monkeypatch.setattr(posting, "booked_cost", lambda cost_minor: booked(cost_minor) + 1)
    with pytest.raises(DatabaseError, match="at what its lots cost"):
        treasury.pay(row, pool=dollars) if move == "payment" else treasury.refund(payment, 10)
    monkeypatch.undo()
    treasury.refund(payment, 10)
