"""Exchange rates, wire settlements and cost basis, in whole numbers only.

A rate says how much of the quote currency one unit of the base currency buys, times ``FX_RATE_SCALE``. Basis is
always shared out from what is left, never from the first total, and whoever takes the last unit takes all the basis
left with it. That is why the parts add up to the whole however often a lot is drawn on or refunded.

The browser runs the same rules; ``fixtures/fx_ledger_vectors.json`` holds both to them.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from apps.finance.domain.enums import FxTransferStatus
from apps.finance.domain.errors import InsufficientFundsError, InvalidTransitionError
from apps.finance.domain.rules import MAX_MINOR
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.domain.money import Currency

FX_RATE_SCALE = 100_000_000
MAX_FX_RATE_SCALED = 10_000_000_000_000
FUNCTIONAL_CURRENCY = Currency.KES
REVIEWED_DEVIATION_BPS = 500
MAX_QUOTE_AGE_DAYS = 3
MAX_QUOTE_SOURCE = 100

WIRE_FEE_ACCOUNT = "5810"
CASH_ACCOUNTS: Mapping[Currency, str] = {
    Currency.KES: "1020-KES",
    Currency.USD: "1010-USD",
    Currency.EUR: "1015-EUR",
    Currency.GBP: "1016-GBP",
}


def position_account(currency: Currency) -> str:
    return f"1095-{currency.value}"


def round_ratio_half_even(numerator: int, denominator: int) -> int:
    if denominator <= 0:
        raise ValueError("A ratio needs a denominator above zero.")
    quotient, remainder = divmod(numerator, denominator)
    twice = 2 * remainder
    if twice > denominator or (twice == denominator and quotient % 2):
        return quotient + 1
    return quotient


def check_rate(rate_scaled: int) -> int:
    if not 0 < rate_scaled <= MAX_FX_RATE_SCALED:
        raise ValidationError("Enter an exchange rate above zero that is not too large to record.")
    return rate_scaled


def convert_minor(amount_minor: int, rate_scaled: int) -> int:
    return round_ratio_half_even(amount_minor * rate_scaled, FX_RATE_SCALE)


def needs_second_person(prior_rate_scaled: int | None, rate_scaled: int) -> bool:
    """A first quote has nothing to be compared with, so it is always checked by somebody else."""
    if prior_rate_scaled is None:
        return True
    return abs(rate_scaled - prior_rate_scaled) * 10_000 > REVIEWED_DEVIATION_BPS * prior_rate_scaled


def quote_is_current(effective_date: date, on: date) -> bool:
    return 0 <= (on - effective_date).days <= MAX_QUOTE_AGE_DAYS


def implied_rate(amount_minor: int, functional_minor: int) -> int:
    """The rate at which an amount is worth what it was valued at."""
    return check_rate(round_ratio_half_even(functional_minor * FX_RATE_SCALE, amount_minor))


_TRANSFER_STEPS: Mapping[FxTransferStatus, frozenset[FxTransferStatus]] = {
    FxTransferStatus.INITIATED: frozenset({FxTransferStatus.APPROVED, FxTransferStatus.CANCELLED}),
    FxTransferStatus.APPROVED: frozenset({FxTransferStatus.SETTLED, FxTransferStatus.CANCELLED}),
}


def move_transfer(status: FxTransferStatus, target: FxTransferStatus) -> FxTransferStatus:
    if target in _TRANSFER_STEPS.get(status, frozenset()):
        return target
    if status == FxTransferStatus.INITIATED:
        raise InvalidTransitionError("This transfer needs an approval before it is settled.")
    raise InvalidTransitionError(f"This transfer is already {status.lower()}.")


class LegSide(StrEnum):
    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


@dataclass(frozen=True, slots=True)
class SettlementLeg:
    account_code: str
    currency: Currency
    side: LegSide
    amount_minor: int
    functional_minor: int


@dataclass(frozen=True, slots=True)
class Basis:
    """An amount held in a pool, with what it cost in the currency it came from and in the functional currency."""

    lot_minor: int
    origin_minor: int
    functional_minor: int

    def __post_init__(self) -> None:
        if min(self.lot_minor, self.origin_minor, self.functional_minor) < 0:
            raise ValueError("Basis is never below zero.")
        if self.lot_minor == 0 and (self.origin_minor or self.functional_minor):
            raise ValueError("Basis cannot outlive the money it belongs to.")

    def plus(self, other: Basis) -> Basis:
        return Basis(
            self.lot_minor + other.lot_minor,
            self.origin_minor + other.origin_minor,
            self.functional_minor + other.functional_minor,
        )

    def minus(self, other: Basis) -> Basis:
        return Basis(
            self.lot_minor - other.lot_minor,
            self.origin_minor - other.origin_minor,
            self.functional_minor - other.functional_minor,
        )

    def share(self, taken_minor: int) -> Basis:
        if not 0 < taken_minor <= self.lot_minor:
            raise ValueError("A share is above zero and no more than what is left.")
        if taken_minor == self.lot_minor:
            return self
        return Basis(
            taken_minor,
            _partial(self.origin_minor, taken_minor, self.lot_minor),
            _partial(self.functional_minor, taken_minor, self.lot_minor),
        )


def _partial(basis_minor: int, taken_minor: int, held_minor: int) -> int:
    """Leaves at least one unit of basis for the money that stays, and may be zero for a very small part."""
    return min(round_ratio_half_even(basis_minor * taken_minor, held_minor), max(basis_minor - 1, 0))


@dataclass(frozen=True, slots=True)
class Settlement:
    net_converted_minor: int
    gross_dest_minor: int
    settled_dest_minor: int
    # What the new lot in the receiving pool cost. Fees are expenses of their own, so they are not in it.
    lot_basis: Basis
    legs: tuple[SettlementLeg, ...]


def _functional_rate(source: Currency, dest: Currency, rate_scaled: int, given: int | None) -> int:
    if FUNCTIONAL_CURRENCY not in (source, dest):
        if given is None:
            raise ValidationError(f"Give the {source}/{FUNCTIONAL_CURRENCY} rate as well.")
        return check_rate(given)
    if given is not None:
        raise ValidationError(f"A transfer to or from {FUNCTIONAL_CURRENCY} takes one rate only.")
    return FX_RATE_SCALE if source == FUNCTIONAL_CURRENCY else rate_scaled


def compute_fx_settlement(
    *,
    source: Currency,
    dest: Currency,
    source_debited_minor: int,
    source_wire_fee_minor: int,
    intermediary_fee_minor: int,
    dest_receiving_fee_minor: int,
    rate_scaled: int,
    source_functional_rate_scaled: int | None = None,
) -> Settlement:
    """Split a wire into legs that balance in each currency and in the functional currency.

    ``source_functional_rate_scaled`` is needed only when neither side is the functional currency. The two position
    accounts carry the same functional amount, so they cancel out."""
    if source == dest:
        raise ValidationError("Choose two different currencies.")
    check_rate(rate_scaled)
    functional_rate = _functional_rate(source, dest, rate_scaled, source_functional_rate_scaled)
    if not 0 < source_debited_minor <= MAX_MINOR:
        raise ValidationError("Enter an amount above zero that is not too large to record.")
    if min(source_wire_fee_minor, intermediary_fee_minor, dest_receiving_fee_minor) < 0:
        raise ValidationError("A fee cannot be below zero.")

    net = source_debited_minor - source_wire_fee_minor - intermediary_fee_minor
    if net <= 0:
        raise ValidationError("The fees leave nothing to convert.")
    gross = convert_minor(net, rate_scaled)
    settled = gross - dest_receiving_fee_minor
    if settled <= 0:
        raise ValidationError("The receiving fee and the rate leave nothing to settle.")

    source_fees = [
        (fee, convert_minor(fee, functional_rate)) for fee in (source_wire_fee_minor, intermediary_fee_minor) if fee
    ]
    converted_functional = convert_minor(net, functional_rate)
    received = Basis(gross, net, converted_functional)
    receiving_fee = received.share(dest_receiving_fee_minor) if dest_receiving_fee_minor else Basis(0, 0, 0)
    lot = received.minus(receiving_fee)

    def leg(account: str, currency: Currency, side: LegSide, amount: int, functional: int) -> SettlementLeg:
        return SettlementLeg(account, currency, side, amount, functional)

    legs = (
        leg(
            CASH_ACCOUNTS[source],
            source,
            LegSide.CREDIT,
            source_debited_minor,
            converted_functional + sum(functional for _, functional in source_fees),
        ),
        *(leg(WIRE_FEE_ACCOUNT, source, LegSide.DEBIT, fee, functional) for fee, functional in source_fees),
        leg(position_account(source), source, LegSide.DEBIT, net, converted_functional),
        leg(position_account(dest), dest, LegSide.CREDIT, gross, converted_functional),
        *(
            (leg(WIRE_FEE_ACCOUNT, dest, LegSide.DEBIT, dest_receiving_fee_minor, receiving_fee.functional_minor),)
            if dest_receiving_fee_minor
            else ()
        ),
        leg(CASH_ACCOUNTS[dest], dest, LegSide.DEBIT, settled, lot.functional_minor),
    )
    if any(one.functional_minor <= 0 for one in legs) or lot.origin_minor <= 0:
        raise ValidationError("This amount, or one of its fees, is too small to value.")
    if any(max(one.amount_minor, one.functional_minor) > MAX_MINOR for one in legs):
        raise ValidationError("This transfer is too large to record.")
    return Settlement(net, gross, settled, lot, legs)


@dataclass(frozen=True, slots=True)
class OpenLot:
    lot_id: uuid.UUID
    remaining: Basis


@dataclass(frozen=True, slots=True)
class LotDraw:
    lot_id: uuid.UUID
    taken: Basis
    left: Basis


def allocate_fifo_lot_draws(lots: Sequence[OpenLot], amount_minor: int) -> tuple[LotDraw, ...]:
    """Take an amount out of lots given oldest first."""
    if amount_minor <= 0:
        raise ValidationError("Enter an amount above zero.")
    draws: list[LotDraw] = []
    wanted = amount_minor
    for lot in lots:
        if wanted == 0:
            break
        if lot.remaining.lot_minor == 0:
            continue
        taken = lot.remaining.share(min(wanted, lot.remaining.lot_minor))
        draws.append(LotDraw(lot.lot_id, taken, lot.remaining.minus(taken)))
        wanted -= taken.lot_minor
    if wanted:
        raise InsufficientFundsError()
    return tuple(draws)


def check_carries_basis(held: Basis) -> Basis:
    """What a lot holds after a refund. Money in a lot always has a cost, and a refund of a few cents may bring none."""
    if held.lot_minor and not (held.origin_minor and held.functional_minor):
        raise ConflictError("This refund is too small to carry any of the original cost. Return a larger amount.")
    return held


@dataclass(frozen=True, slots=True)
class OpenConsumption:
    """What one draw took from one lot, less what refunds have already put back."""

    consumption_id: uuid.UUID
    lot_id: uuid.UUID
    remaining: Basis


@dataclass(frozen=True, slots=True)
class LotRestoration:
    consumption_id: uuid.UUID
    lot_id: uuid.UUID
    restored: Basis
    left: Basis


def allocate_telescoping_restoration(
    consumptions: Sequence[OpenConsumption], amount_minor: int
) -> tuple[LotRestoration, ...]:
    """Put a refund back into the lots it was drawn from, given in the order they were drawn on.

    The last draw is undone first, so the oldest lots stay used up and the next payment still takes the oldest
    money left."""
    if amount_minor <= 0:
        raise ValidationError("Enter an amount above zero.")
    restorations: list[LotRestoration] = []
    wanted = amount_minor
    for one in reversed(consumptions):
        if wanted == 0:
            break
        if one.remaining.lot_minor == 0:
            continue
        restored = one.remaining.share(min(wanted, one.remaining.lot_minor))
        restorations.append(LotRestoration(one.consumption_id, one.lot_id, restored, one.remaining.minus(restored)))
        wanted -= restored.lot_minor
    if wanted:
        raise ConflictError("This refund is larger than what is left of the payment.")
    return tuple(restorations)
