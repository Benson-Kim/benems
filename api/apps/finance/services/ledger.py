"""Writes the legs of each movement of money. The caller holds the pool and has changed its balance by the same
amount; the database checks both at commit."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.finance.domain.enums import MovementKind
from apps.finance.models import FundMovement, FundPool, FundPoolWithdrawal, FXConversionTransfer, MissionAllocation
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser


def record_deposit(pool: FundPool, amount_minor: int, *, reference: str, by: AppUser, now: datetime) -> FundMovement:
    return FundMovement.objects.create(
        transfer_group_id=uuid.uuid4(),
        kind=MovementKind.POOL_DEPOSIT.value,
        fund_pool=pool,
        currency=pool.currency,
        delta_minor=amount_minor,
        reference=reference,
        recorded_by=by,
        recorded_at=now,
    )


def record_withdrawal(withdrawal: FundPoolWithdrawal, *, by: AppUser, now: datetime) -> FundMovement:
    return FundMovement.objects.create(
        transfer_group_id=uuid.uuid4(),
        kind=MovementKind.POOL_WITHDRAWAL.value,
        fund_pool_id=withdrawal.fund_pool_id,
        withdrawal=withdrawal,
        currency=withdrawal.currency,
        delta_minor=-withdrawal.amount_minor,
        reference=withdrawal.reference,
        recorded_by=by,
        recorded_at=now,
    )


def record_exchange(transfer: FXConversionTransfer, *, by: AppUser, now: datetime) -> tuple[FundMovement, FundMovement]:
    """Two legs under one transfer, each in the currency of its own pool: out of one, and into the other."""
    group = uuid.uuid4()

    def leg(kind: MovementKind, pool: FundPool, delta_minor: int) -> FundMovement:
        return FundMovement.objects.create(
            transfer_group_id=group,
            kind=kind.value,
            fund_pool=pool,
            fx_transfer=transfer,
            currency=pool.currency,
            delta_minor=delta_minor,
            reference=transfer.reference,
            recorded_by=by,
            recorded_at=now,
        )

    return (
        leg(MovementKind.FX_TRANSFER_OUT, transfer.source_pool, -transfer.source_debited_minor),
        leg(MovementKind.FX_TRANSFER_IN, transfer.dest_pool, transfer.settled_dest_minor),
    )


def record_disbursement(allocation: MissionAllocation, pool: FundPool, *, by: AppUser, now: datetime) -> FundMovement:
    """Two legs under one transfer: out of the pool, and to the event. Returns the pool's leg."""
    transfer = uuid.uuid4()
    reference = allocation.disbursement_reference
    debit = FundMovement(
        kind=MovementKind.POOL_ALLOCATION_DEBIT.value, fund_pool=pool, delta_minor=-allocation.amount_minor
    )
    for leg in (
        debit,
        FundMovement(
            kind=MovementKind.ALLOCATION_DISBURSEMENT.value,
            event_id=allocation.event_id,
            event_scope_kind=ScopeType.EVENT.value,
            delta_minor=allocation.amount_minor,
        ),
    ):
        leg.transfer_group_id = transfer
        leg.allocation = allocation
        leg.currency = allocation.currency
        leg.reference = reference
        leg.recorded_by = by
        leg.recorded_at = now
        leg.save(force_insert=True)
    return debit


def record_refund(
    payment: FundMovement,
    paid_to: FundMovement | None,
    amount_minor: int,
    *,
    reference: str,
    by: AppUser,
    now: datetime,
) -> FundMovement:
    """The legs of a payment the other way round: into the pool, and out of the event if an allocation was paid.
    ``payment`` is the pool's leg and ``paid_to`` the event's. Returns the pool's leg."""
    group = uuid.uuid4()

    def leg(kind: MovementKind, of: FundMovement, delta_minor: int) -> FundMovement:
        return FundMovement.objects.create(
            transfer_group_id=group,
            kind=kind.value,
            fund_pool_id=of.fund_pool_id,
            event_id=of.event_id,
            event_scope_kind=of.event_scope_kind,
            allocation_id=of.allocation_id,
            withdrawal_id=of.withdrawal_id,
            refunds=of,
            currency=of.currency,
            delta_minor=delta_minor,
            reference=reference,
            recorded_by=by,
            recorded_at=now,
        )

    credit = leg(MovementKind.POOL_REFUND, payment, amount_minor)
    if paid_to is not None:
        leg(MovementKind.ALLOCATION_REFUND, paid_to, -amount_minor)
    return credit
