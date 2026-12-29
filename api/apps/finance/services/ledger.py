"""Writes the legs of each movement of money. The caller holds the pool and has changed its balance by the same
amount; the database checks both at commit."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.finance.domain.enums import MovementKind
from apps.finance.models import FundMovement, FundPool, FundPoolWithdrawal, MissionAllocation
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
