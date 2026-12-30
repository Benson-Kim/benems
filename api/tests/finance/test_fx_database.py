"""What the database itself refuses about rates, wires and lots, whichever code asks."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from django.db import DatabaseError, connection, transaction
from django.db.models import F, Model
from django.utils import timezone

from apps.finance.db import exchange_rules
from apps.finance.domain import fx
from apps.finance.domain.ledger import JournalSourceKind
from apps.finance.domain.rules import MAX_MINOR, local_day
from apps.finance.models import (
    FundMovement,
    FundPool,
    FundPoolRefund,
    FXConversionTransfer,
    FXLot,
    FXLotConsumption,
    FXLotRestoration,
    FXRateQuote,
    JournalBatch,
)
from apps.finance.services import journal, lots
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction
from tests.conftest import as_probe, context_of
from tests.finance.support import REASON, Treasury, across, fresh, new_pool

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_authz,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database", "probe_role"),
]
KES, USD = Currency.KES, Currency.USD
RATE = 129 * fx.FX_RATE_SCALE + fx.FX_RATE_SCALE // 2
TABLES: list[type[Model]] = [FXRateQuote, FXConversionTransfer, FXLot, FXLotConsumption]
WRITTEN_ONCE: list[type[Model]] = [FXLotConsumption, FXLotRestoration]


def server(by: AppUser) -> ActorContext:
    """The server's rights, in this person's name."""
    return replace(context_of(by), is_system=True)


def settle() -> None:
    """Run the checks that otherwise wait for the end of the transaction."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def refused(by: AppUser, change: Callable[[], object], match: str, sqlstate: str = "42501") -> None:
    def change_and_finish() -> None:
        with rls_transaction(server(by)):
            change()
            settle()

    with pytest.raises(DatabaseError, match=match) as caught:
        change_and_finish()
    assert getattr(caught.value.__cause__, "sqlstate", "") == sqlstate


@pytest.fixture
def dollars(treasury: Treasury) -> FundPool:
    pool = new_pool(treasury.keeper, USD)
    treasury.fund(1_000_000, pool)
    return pool


@pytest.fixture
def full(treasury: Treasury, dollars: FundPool) -> Treasury:
    """A settled wire and a payment out of what it brought."""
    treasury.settle(treasury.agreed(treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 10_000)))
    treasury.spend(60_000)
    treasury.spend(5_000)
    settle()
    return treasury


def first_payment() -> FXLotConsumption:
    return FXLotConsumption.objects.filter(movement__allocation__isnull=False).earliest("recorded_at")


def test_only_treasury_staff_read_rates_wires_and_lots(full: Treasury) -> None:
    outsiders = [full.drafter, full.budgeter, across(Role.FINANCE_OFFICER), across(Role.SCHOLARSHIP_REVIEWER)]
    for model in TABLES:
        rows = model._default_manager
        with as_probe(context_of(full.keeper)):
            assert rows.exists(), model
        for ctx in (*map(context_of, outsiders), None):
            with as_probe(ctx):
                assert not rows.exists(), model


@pytest.mark.parametrize("model", TABLES)
def test_nobody_writes_these_tables_in_their_own_right(full: Treasury, model: type[Model]) -> None:
    rows = model._default_manager
    with as_probe(context_of(full.keeper)):
        assert rows.update(id=F("id")) == 0
        assert rows.all()._raw_delete("default") == 0
    with rls_transaction(SYSTEM_CONTEXT):
        row = rows.first()
    assert row is not None
    row.pk = None
    row._state.adding = True
    with pytest.raises(DatabaseError), transaction.atomic(), as_probe(context_of(full.keeper)):
        row.save(force_insert=True)


@pytest.mark.parametrize("model", WRITTEN_ONCE)
@pytest.mark.parametrize("statement", ["UPDATE {t} SET id = id", "DELETE FROM {t}", "TRUNCATE {t} CASCADE"])
def test_what_payments_and_refunds_moved_never_changes(full: Treasury, model: type[Model], statement: str) -> None:
    table = model._meta.db_table
    if model is FXLotRestoration:
        with rls_transaction(SYSTEM_CONTEXT):
            payment = first_payment().movement
        full.refund(payment, 10)
    with connection.cursor() as cursor:
        # The table cannot be altered while checks on the new rows are still waiting.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        # The test setup switches these off so that it can empty tables between tests.
        cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER {table}_no_truncate")
    with (
        pytest.raises(DatabaseError) as caught,
        rls_transaction(server(full.keeper)),
        connection.cursor() as cursor,
    ):
        cursor.execute(statement.format(t=table))
    assert getattr(caught.value.__cause__, "sqlstate", "") == "42501"


def put_back(treasury: Treasury, amount: int, **wrong: Any) -> None:
    """A refund of the first payment written past every service, with ``wrong`` in place of what it should put back."""
    with rls_transaction(server(treasury.keeper)):
        drawn = first_payment()
        said = FundPoolRefund.objects.create(
            fund_pool=treasury.pool, payment=drawn.movement, amount_minor=amount, recorded_by=treasury.keeper
        )
    with rls_transaction(server(treasury.second)):
        pool = fresh(treasury.pool)
        FundPool.objects.filter(pk=pool.pk).update(balance_minor=F("balance_minor") + amount, version=F("version") + 1)
        leg = FundMovement.objects.create(
            transfer_group_id=drawn.pk,
            kind="POOL_REFUND",
            currency="KES",
            delta_minor=amount,
            fund_pool=pool,
            allocation_id=drawn.movement.allocation_id,
            refunds=drawn.movement,
            recorded_by=treasury.second,
        )
        said.confirm(leg, treasury.second, timezone.now())
        FXLot.objects.filter(pk=drawn.lot_id).update(
            remaining_lot_minor=F("remaining_lot_minor") + amount,
            remaining_functional_kes_minor=F("remaining_functional_kes_minor") + amount,
        )
        FXLotRestoration.objects.create(
            consumption=drawn,
            movement=leg,
            position=1,
            **{"lot_minor": amount, "origin_basis_minor": 0, "functional_kes_minor": amount, **wrong},
        )
        with connection.cursor() as cursor:
            for trigger, _, _, _, _ in exchange_rules.CHECKS:
                cursor.execute(f"SET CONSTRAINTS {trigger} IMMEDIATE")
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


@pytest.mark.parametrize(
    ("amount", "wrong", "match"),
    [
        (10, {"origin_basis_minor": 1}, "a lot holds what it started with"),
        (10, {"lot_minor": 9, "functional_kes_minor": 9}, "a lot holds what it started with"),
        (60_001, {}, "refunds put back no more than the payment took"),
        # The last of the money brings all of its cost with it.
        (60_000, {}, "refunds put back no more than the payment took"),
    ],
)
def test_a_refund_never_puts_back_more_or_less_than_it_says(
    full: Treasury, amount: int, wrong: dict[str, Any], match: str
) -> None:
    with pytest.raises(DatabaseError, match=match):
        put_back(full, amount, **wrong)


def test_what_a_refund_puts_back_names_the_refund_and_not_the_payment(full: Treasury) -> None:
    def name_the_payment() -> None:
        drawn = first_payment()
        parts = {"lot_minor": 30, "origin_basis_minor": 0, "functional_kes_minor": 30}
        FXLotRestoration.objects.create(consumption=drawn, movement_id=drawn.movement_id, position=1, **parts)
        FXLot.objects.filter(pk=drawn.lot_id).update(
            **{f"remaining_{name}": F(f"remaining_{name}") + amount for name, amount in parts.items()}
        )

    refused(full.keeper, name_the_payment, "a refund goes back into the lots its payment took from", "23514")


def test_a_lot_changes_only_with_the_money(full: Treasury) -> None:
    mine = FXLot.objects.filter(fund_pool=full.pool)
    check = "23514"
    changes: list[tuple[dict[str, Any], str, str]] = [
        ({"acquired_lot_minor": 1}, "fixed column", "42501"),
        ({"origin_currency": "EUR"}, "fixed column", "42501"),
        ({"remaining_origin_basis_minor": F("remaining_origin_basis_minor") - 1}, "a lot holds what it", check),
        ({"remaining_origin_basis_minor": -1}, "basis_leaves_with_the_money", check),
        (
            {"remaining_lot_minor": 0, "remaining_functional_kes_minor": 0},
            "basis_leaves_with_the_money",
            check,
        ),
        ({"remaining_functional_kes_minor": F("remaining_functional_kes_minor") - 1}, "worth_themselves", check),
    ]
    for change, match, sqlstate in changes:
        refused(full.keeper, lambda change=change: mine.update(**change), match, sqlstate)  # type: ignore[misc]


def test_a_payment_that_names_no_lot_is_refused(full: Treasury) -> None:
    def unpaid() -> None:
        FundPool.objects.filter(pk=full.pool.pk).update(balance_minor=F("balance_minor") - 5, version=F("version") + 1)

    refused(full.keeper, unpaid, "a pool holds what", "23514")


@pytest.mark.parametrize(
    ("positions", "match", "sqlstate"),
    [
        ([2], "is traced to its lots", "23514"),
        ([2, 3], "is traced to its lots", "23514"),
        ([3, 2], "is traced to its lots", "23514"),
        ([3], "with no gaps", "23514"),
        ([0], "with no gaps", "23514"),
        ([4, 2], "with no gaps", "23514"),
        ([1, 2], "unique_position", "23505"),
    ],
    ids=str,
)
def test_nothing_more_is_taken_for_a_payment_later(
    full: Treasury, positions: list[int], match: str, sqlstate: str
) -> None:
    for _ in positions:
        full.fund(10)
    settle()
    with rls_transaction(SYSTEM_CONTEXT):
        payment = first_payment().movement
        untouched = list(FXLot.objects.filter(fund_pool=full.pool, origin_currency="KES"))

    def take() -> None:
        parts = {"lot_minor": 1, "origin_basis_minor": 1, "functional_kes_minor": 1}
        for lot, position in zip(untouched, positions, strict=True):
            FXLotConsumption.objects.create(lot=lot, movement=payment, position=position, **parts)
            FXLot.objects.filter(pk=lot.pk).update(**{f"remaining_{name}": 9 for name in parts})

    refused(full.keeper, take, match, sqlstate)


@pytest.mark.parametrize("missing", [0, 1, 2], ids=["first", "middle", "last"])
def test_a_payment_with_a_missing_draw_is_refused(
    treasury: Treasury, monkeypatch: pytest.MonkeyPatch, missing: int
) -> None:
    # In shillings the ledger would refuse a payment that costs less than itself, before the database is asked.
    dollars = new_pool(treasury.keeper, USD)
    for _ in range(3):
        treasury.fund(10, dollars)
    row = treasury.approved(amount=30, currency=USD)
    settle()
    allocate = fx.allocate_fifo_lot_draws

    def leave_one_out(held: list[fx.OpenLot], amount_minor: int) -> list[fx.LotDraw]:
        return [draw for place, draw in enumerate(allocate(held, amount_minor)) if place != missing]

    def pay() -> None:
        with transaction.atomic():
            treasury.pay(row, pool=dollars)
            settle()

    with monkeypatch.context() as faulty:
        faulty.setattr(fx, "allocate_fifo_lot_draws", leave_one_out)
        with pytest.raises(DatabaseError, match=r"what is left of its lots|is traced to its lots"):
            pay()
    pay()
    assert fresh(dollars).balance_minor == 0


def test_a_lot_is_what_its_movement_brought(full: Treasury) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        lot = FXLot.objects.get(fund_pool=full.pool)
    values = {
        "fund_pool": full.pool,
        "currency": "KES",
        "origin_currency": "KES",
        "acquired_on": lot.acquired_on,
        **dict.fromkeys(("acquired_lot_minor", "acquired_origin_basis_minor", "acquired_functional_kes_minor"), 5),
        **dict.fromkeys(("remaining_lot_minor", "remaining_origin_basis_minor", "remaining_functional_kes_minor"), 5),
    }
    refused(full.keeper, lambda: FXLot.objects.create(**values), "only the first lot of a pool")
    refused(
        full.keeper,
        lambda: FXLot.objects.create(**values, movement_id=lot.movement_id),
        "a lot is what one movement brought",
    )
    refused(
        full.keeper,
        lambda: FXLot.objects.create(**{**values, "remaining_lot_minor": 4}),
        "a lot starts whole",
    )


def test_a_lot_is_worth_what_the_ledger_counted(
    treasury: Treasury, dollars: FundPool, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = treasury.agreed(treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000))
    settle()
    add = lots.add

    def add_wrongly(movement: FundMovement, basis: fx.Basis, *, origin: Currency) -> FXLot:
        return add(movement, replace(basis, functional_minor=basis.functional_minor + 1), origin=origin)

    def deposit() -> None:
        with transaction.atomic():
            treasury.fund(1_000, dollars)
            settle()

    monkeypatch.setattr(lots, "add", add_wrongly)
    with pytest.raises(DatabaseError, match="worth in shillings what the ledger counted"):
        deposit()
    monkeypatch.undo()
    deposit()
    treasury.settle(row)
    settle()


# --- Rates ----------------------------------------------------------------------------------------


def write_quote(by: AppUser, **extra: Any) -> FXRateQuote:
    now = timezone.now()
    return FXRateQuote.objects.create(
        **{
            "base_currency": "USD",
            "quote_currency": "KES",
            "rate_scaled": RATE,
            "effective_date": local_day(now),
            "quote_source": "Central bank",
            "needs_approval": True,
            "recorded_by": by,
            "created_at": now,
            **extra,
        }
    )


def test_a_rate_that_stands_out_cannot_skip_the_second_person(treasury: Treasury) -> None:
    keeper, today = treasury.keeper, local_day(timezone.now())
    refused(keeper, lambda: write_quote(keeper, needs_approval=False), "a first, distant or replacing rate")
    refused(keeper, lambda: write_quote(treasury.second), "a rate names the person who recorded it")
    refused(
        keeper, lambda: write_quote(keeper, effective_date=today + timedelta(days=1)), "not recorded before its day"
    )
    used = treasury.quote(USD, KES, RATE, day=today - timedelta(days=1))
    compared = {"prior_quote": used, "prior_rate_scaled": RATE}
    refused(keeper, lambda: write_quote(keeper), "compared with the latest one in use")
    refused(
        keeper, lambda: write_quote(keeper, prior_quote=used, prior_rate_scaled=2 * RATE), "compared with the latest"
    )
    refused(
        keeper,
        lambda: write_quote(keeper, **compared, rate_scaled=2 * RATE, needs_approval=False),
        "a first, distant or replacing rate",
    )
    crept = treasury.quote(USD, KES, RATE * 104 // 100, day=today, approved=False)
    assert crept.is_usable
    from_there = {"prior_quote": crept, "prior_rate_scaled": crept.rate_scaled, "rate_scaled": RATE * 108 // 100}
    tomorrow = timezone.now() + timedelta(days=1)
    next_day = {"created_at": tomorrow, "effective_date": local_day(tomorrow)}
    refused(
        keeper,
        lambda: write_quote(keeper, **from_there, **next_day, needs_approval=False),
        "a first, distant or replacing rate",
    )
    waiting = treasury.quote(USD, KES, 2 * RATE, approved=False)
    mine = FXRateQuote.objects.filter(pk=waiting.pk)
    approval = {"approved_at": timezone.now(), "version": 2}
    refused(keeper, lambda: mine.update(approved_by=keeper, **approval), "approved_by_another", "23514")
    refused(keeper, lambda: mine.update(approved_by=treasury.second, **approval), "names the person who gave it")
    refused(keeper, lambda: mine.update(rate_scaled=1, version=2), "fixed column")
    refusal = {"rejected_at": timezone.now(), "rejection_reason": REASON, "version": 2}
    for change, match, sqlstate in (
        ({**refusal, "rejected_by": treasury.second}, "names the person who did it", "42501"),
        ({**refusal, "rejected_by": keeper, "rejection_reason": " "}, "rejected_while_waiting", "23514"),
        ({**refusal, "rejected_by": keeper, "version": 3}, "counts one version", "42501"),
        ({"version": 2}, "is approved or turned down", "42501"),
        ({**refusal, "rejected_by": keeper, "approved_by": keeper, **approval}, "is approved or turned", "42501"),
    ):
        refused(keeper, lambda change=change: mine.update(**change), match, sqlstate)  # type: ignore[misc]
    refused(keeper, lambda: write_quote(keeper, rejected_by=keeper, **{**refusal, "version": 1}), "", "42501")
    with rls_transaction(server(keeper)):
        mine.update(rejected_by=keeper, **refusal)
    again = {"approved_by": treasury.second, "approved_at": timezone.now(), "version": 3}
    refused(treasury.second, lambda: mine.update(**again), "turned down never changes")
    decided = FXRateQuote.objects.filter(pk=used.pk)
    refused(keeper, lambda: decided.update(rejected_by=keeper, **{**refusal, "version": 3}), "in use never changes")


# --- Wires ----------------------------------------------------------------------------------------


def write_transfer(treasury: Treasury, dollars: FundPool, quote: FXRateQuote, **extra: Any) -> FXConversionTransfer:
    return FXConversionTransfer.objects.create(
        **{
            "source_pool": dollars,
            "source_currency": "USD",
            "dest_pool": treasury.pool,
            "dest_currency": "KES",
            "rate_quote": quote,
            "rate_scaled": quote.rate_scaled,
            "source_debited_minor": 1_000,
            "net_converted_minor": 1_000,
            "gross_dest_minor": 129_500,
            "settled_dest_minor": 129_500,
            "initiated_by": treasury.keeper,
            **extra,
        }
    )


def test_the_figures_of_a_wire_add_up(treasury: Treasury, dollars: FundPool) -> None:
    quote = treasury.quote(USD, KES, RATE)
    wrong: list[tuple[dict[str, Any], str]] = [
        ({"source_wire_fee_minor": 1}, "source_adds_up"),
        ({"dest_receiving_fee_minor": 1}, "dest_adds_up"),
        ({"gross_dest_minor": 129_501, "settled_dest_minor": 129_501}, "converted_at_its_rate"),
        (
            {
                "source_wire_fee_minor": -1,
                "net_converted_minor": 1_001,
                "gross_dest_minor": 129_630,
                "settled_dest_minor": 129_630,
            },
            "figures_in_range",
        ),
        ({"dest_currency": "USD"}, "known_values"),
    ]
    for change, constraint in wrong:
        sqlstate = "42501" if "dest_currency" in change else "23514"
        match = "uses rates that are approved" if "dest_currency" in change else constraint
        refused(
            treasury.keeper,
            lambda change=change: write_transfer(treasury, dollars, quote, **change),  # type: ignore[misc]
            match,
            sqlstate,
        )
    refused(
        treasury.keeper,
        lambda: write_transfer(treasury, dollars, quote, rate_scaled=RATE + 1),
        "uses rates that are approved",
    )
    late = timezone.now() + timedelta(days=4)
    refused(
        treasury.keeper,
        lambda: write_transfer(treasury, dollars, quote, created_at=late),
        "no more than 3 days old",
    )


@pytest.mark.parametrize(
    ("rate", "net", "gross"),
    [
        (fx.FX_RATE_SCALE, MAX_MINOR, MAX_MINOR),
        (fx.MAX_FX_RATE_SCALED, 90_071_992_547, 9_007_199_254_700_000),
        (1, MAX_MINOR, 90_071_993),
    ],
)
def test_the_largest_figures_are_checked_without_overflow(
    treasury: Treasury, dollars: FundPool, rate: int, net: int, gross: int
) -> None:
    quote = treasury.quote(USD, KES, rate)
    figures = {"source_debited_minor": net, "net_converted_minor": net}
    with rls_transaction(server(treasury.keeper)):
        row = write_transfer(treasury, dollars, quote, **figures, gross_dest_minor=gross, settled_dest_minor=gross)
        assert row.settlement().gross_dest_minor == gross
    refused(
        treasury.keeper,
        lambda: write_transfer(
            treasury, dollars, quote, **figures, gross_dest_minor=gross - 1, settled_dest_minor=gross - 1
        ),
        "converted_at_its_rate",
        "23514",
    )


def test_the_database_rounds_as_the_domain_does() -> None:
    chosen = random.Random(20_261_229)  # noqa: S311
    pairs = [(chosen.randint(1, MAX_MINOR), chosen.randint(1, fx.MAX_FX_RATE_SCALED)) for _ in range(500)]
    # Exact halves, which go to the even number.
    pairs += [(odd, fx.FX_RATE_SCALE // 2) for odd in range(1, 200, 2)]
    pairs += [(MAX_MINOR, fx.MAX_FX_RATE_SCALED), (MAX_MINOR, fx.FX_RATE_SCALE // 2)]
    [condition] = [text for _, name, text in exchange_rules.CONDITIONS if name.endswith("converted_at_its_rate")]
    nets, rates = zip(*pairs, strict=True)
    grosses = [fx.convert_minor(net, rate) for net, rate in pairs]
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT count(*) FILTER (WHERE {condition}), count(*) "  # noqa: S608
            "FROM unnest(%s::bigint[], %s::bigint[], %s::numeric[]) "
            "AS t(net_converted_minor, rate_scaled, gross_dest_minor)",
            [list(nets), list(rates), grosses],
        )
        assert cursor.fetchone() == (len(pairs), len(pairs))


def test_each_step_of_a_wire_names_who_took_it(treasury: Treasury, dollars: FundPool) -> None:
    row = treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000)
    mine, now = FXConversionTransfer.objects.filter(pk=row.pk), timezone.now()
    approve = {"status": "APPROVED", "approved_at": now, "version": 2}
    refused(treasury.keeper, lambda: mine.update(approved_by=treasury.keeper, **approve), "by_another", "23514")
    refused(treasury.keeper, lambda: mine.update(approved_by=treasury.second, **approve), "names the person")
    refused(treasury.keeper, lambda: mine.update(settled_dest_minor=1, version=2), "fixed column")
    refused(
        treasury.third,
        lambda: mine.update(status="SETTLED", settled_by=treasury.third, settled_at=now, version=2),
        "started, then approved, then settled",
    )
    treasury.agreed(row)
    with rls_transaction(SYSTEM_CONTEXT):
        deposit = FundMovement.objects.get(fund_pool=dollars)
    refused(
        treasury.third,
        lambda: mine.update(
            status="SETTLED",
            settled_by=treasury.third,
            settled_at=now,
            journal_batch=deposit.journal_batch,
            version=3,
        ),
        "a settled transfer has moved the money",
        "23514",
    )


def test_a_wire_is_not_approved_at_a_rate_corrected_since(treasury: Treasury, dollars: FundPool) -> None:
    row = treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000)
    treasury.quote(USD, KES, RATE + 1)
    approval = {"status": "APPROVED", "approved_by": treasury.second, "approved_at": timezone.now(), "version": 2}
    refused(
        treasury.second,
        lambda: FXConversionTransfer.objects.filter(pk=row.pk).update(**approval),
        "not approved at a rate that was corrected",
    )


def test_only_a_wire_has_an_entry_for_an_exchange_and_no_other(
    treasury: Treasury, dollars: FundPool, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = treasury.agreed(treasury.started(dollars, treasury.pool, treasury.quote(USD, KES, RATE), 1_000))
    settle()
    post_movement = journal._post_movement
    mistaken: list[tuple[JournalSourceKind, Callable[[], object], str]] = [
        (JournalSourceKind.POOL_WITHDRAWAL, lambda: treasury.settle(row), "finance_fxtransfer_has_its_entry"),
        (
            JournalSourceKind.FX_CONVERSION,
            lambda: treasury.fund(1_000, dollars),
            "finance_exchange_entry_has_its_transfer",
        ),
    ]
    for kind, move, constraint in mistaken:

        def post_as(_: JournalSourceKind, *args: Any, kind: JournalSourceKind = kind, **named: Any) -> JournalBatch:
            return post_movement(kind, *args, **named)

        def move_and_finish(move: Callable[[], object] = move) -> None:
            with transaction.atomic():
                move()
                settle()

        monkeypatch.setattr(journal, "_post_movement", post_as)
        with pytest.raises(DatabaseError) as caught:
            move_and_finish()
        diagnosis = getattr(caught.value.__cause__, "diag", None)
        assert getattr(diagnosis, "constraint_name", "") == constraint
    monkeypatch.undo()
    treasury.settle(row)
    settle()


def test_the_database_holds_the_same_rules_as_the_domain() -> None:
    assert set(exchange_rules.POOL_VIEW) == {role.value for role in RULES[Action.FINANCE_POOL_VIEW].roles}
    assert exchange_rules.SCALE == fx.FX_RATE_SCALE
    assert exchange_rules.REVIEWED_BPS == fx.REVIEWED_DEVIATION_BPS
    assert exchange_rules.QUOTE_AGE_DAYS == fx.MAX_QUOTE_AGE_DAYS
    with connection.cursor() as cursor:
        cursor.execute("SELECT reloptions FROM pg_class WHERE relname = 'finance_fxlot'")
        assert cursor.fetchone() == (["fillfactor=85"],)
        cursor.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'idx_finance_fxlot_fifo_open'")
        [definition] = cursor.fetchone()
    assert "(fund_pool_id, acquired_on, acquired_at, id) WHERE (remaining_lot_minor > 0)" in definition
