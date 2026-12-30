"""What the money in each pool cost. Every movement into a pool opens a lot, and every payment takes from the oldest.

Call everything here with system rights, holding the pool: nobody else can change its lots meanwhile. Lots are locked
after the records a payment settles and before the fiscal period its entry is posted to."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime

from django.db.models import QuerySet

from apps.finance.domain import fx
from apps.finance.domain.fx import Basis, OpenConsumption, OpenLot
from apps.finance.domain.rules import local_day
from apps.finance.locks import Step, before_locking
from apps.finance.models import FundMovement, FundPool, FXLot, FXLotConsumption, FXLotRestoration
from apps.finance.services.rates import rate_on
from apps.platform.domain.errors import ConflictError
from apps.platform.domain.money import Currency

OLDEST_FIRST = ("acquired_on", "acquired_at", "id")
_READ_AT_ONCE = 200
# The database checks every lot of a payment before it is saved, and gives that a few seconds.
MAX_LOTS_PER_PAYMENT = 2_000


def _pool_of(movement: FundMovement) -> FundPool:
    if movement.fund_pool is None:
        raise ValueError("Lots belong to the leg of the fund pool.")
    return movement.fund_pool


def _open_lot(
    pool: FundPool, basis: Basis, *, origin: Currency, at: datetime, movement: FundMovement | None = None
) -> FXLot:
    return FXLot.objects.create(
        fund_pool=pool,
        currency=pool.currency,
        origin_currency=origin.value,
        movement=movement,
        acquired_on=local_day(at),
        acquired_at=at,
        acquired_lot_minor=basis.lot_minor,
        acquired_origin_basis_minor=basis.origin_minor,
        acquired_functional_kes_minor=basis.functional_minor,
        remaining_lot_minor=basis.lot_minor,
        remaining_origin_basis_minor=basis.origin_minor,
        remaining_functional_kes_minor=basis.functional_minor,
    )


def _open_earlier_balance(pool: FundPool, moved_minor: int, now: datetime) -> None:
    """A lot for what a pool held before it had any. What that money cost at the time is on record nowhere, so it is
    valued at the rate of the day."""
    held = pool.balance_minor - moved_minor
    if held <= 0 or FXLot.objects.filter(fund_pool=pool).exists():
        return
    currency = Currency(pool.currency)
    worth = fx.convert_minor(held, rate_on(currency, local_day(now)))
    _open_lot(pool, Basis(held, held, worth), origin=currency, at=pool.created_at)


def add(movement: FundMovement, basis: Basis, *, origin: Currency) -> FXLot:
    """The lot that ``movement`` brought into its pool."""
    pool = _pool_of(movement)
    _open_earlier_balance(pool, movement.delta_minor, movement.recorded_at)
    return _open_lot(pool, basis, origin=origin, at=movement.recorded_at, movement=movement)


def _open_lots(pool: FundPool) -> QuerySet[FXLot]:
    return FXLot.objects.filter(fund_pool=pool, remaining_lot_minor__gt=0).order_by(*OLDEST_FIRST)


def _hold_oldest(pool: FundPool, amount_minor: int, *, way_out: str) -> list[FXLot]:
    """Only as many lots as the payment needs, however many the pool has."""
    wanted, ids = amount_minor, []
    for lot_id, left in _open_lots(pool).values_list("pk", "remaining_lot_minor").iterator(chunk_size=_READ_AT_ONCE):
        ids.append(lot_id)
        wanted -= left
        if wanted <= 0:
            break
        if len(ids) == MAX_LOTS_PER_PAYMENT:
            raise ConflictError(
                f"This payment is made up of more than {MAX_LOTS_PER_PAYMENT:,} sums that came into the pool, "
                f"too many to move at once. {way_out}"
            )
    before_locking(Step.FX_LOT, ids)
    return list(_open_lots(pool).filter(pk__in=ids).select_for_update(no_key=True))


def draw(movement: FundMovement) -> None:
    """Take a payment out of the oldest lots of its pool. ``movement`` is the pool's leg."""
    pool, amount = _pool_of(movement), -movement.delta_minor
    _open_earlier_balance(pool, movement.delta_minor, movement.recorded_at)
    way_out = (
        "Record the payment in two or more parts."
        if movement.fx_transfer_id is None
        else "Cancel this transfer and start two or more smaller ones."
    )
    held = {lot.pk: lot for lot in _hold_oldest(pool, amount, way_out=way_out)}
    draws = fx.allocate_fifo_lot_draws([OpenLot(lot.pk, lot.remaining) for lot in held.values()], amount)
    # All but the last lot are used up, so one statement empties them however many there are.
    FXLot.use_up([one.lot_id for one in draws if one.left.lot_minor == 0])
    for one in draws:
        if one.left.lot_minor:
            held[one.lot_id].keep(one.left)
    FXLotConsumption.objects.bulk_create(
        FXLotConsumption(
            lot=held[one.lot_id],
            movement=movement,
            position=position,
            lot_minor=one.taken.lot_minor,
            origin_basis_minor=one.taken.origin_minor,
            functional_kes_minor=one.taken.functional_minor,
            recorded_at=movement.recorded_at,
        )
        for position, one in enumerate(draws, start=1)
    )


def _still_drawn(consumptions: list[FXLotConsumption]) -> list[OpenConsumption]:
    returned: defaultdict[uuid.UUID, Basis] = defaultdict(lambda: Basis(0, 0, 0))
    for one in FXLotRestoration.objects.filter(consumption__in=consumptions):
        returned[one.consumption_id] = returned[one.consumption_id].plus(one.restored)
    return [OpenConsumption(one.pk, one.lot_id, one.taken.minus(returned[one.pk])) for one in consumptions]


def restore(payment: FundMovement, refund: FundMovement) -> None:
    """Put money that came back into the lots it was paid from. Both movements are legs of the same pool."""
    if payment.fund_pool_id != refund.fund_pool_id:
        raise ConflictError("A refund goes back to the fund pool that paid.")
    consumptions = list(FXLotConsumption.objects.filter(movement=payment).order_by("position"))
    lot_ids = {one.lot_id for one in consumptions}
    before_locking(Step.FX_LOT, lot_ids)
    held = {
        lot.pk: lot
        for lot in FXLot.objects.filter(pk__in=lot_ids).order_by(*OLDEST_FIRST).select_for_update(no_key=True)
    }
    parts = fx.allocate_telescoping_restoration(_still_drawn(consumptions), refund.delta_minor)
    for part in parts:
        lot = held[part.lot_id]
        lot.keep(lot.remaining.plus(part.restored))
    FXLotRestoration.objects.bulk_create(
        FXLotRestoration(
            consumption_id=part.consumption_id,
            movement=refund,
            lot_minor=part.restored.lot_minor,
            origin_basis_minor=part.restored.origin_minor,
            functional_kes_minor=part.restored.functional_minor,
            recorded_at=refund.recorded_at,
        )
        for part in parts
    )
