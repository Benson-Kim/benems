"""Money that comes back from a payment a fund pool made, whole or in part."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.finance.domain import rules
from apps.finance.domain.enums import MovementKind
from apps.finance.models import FundMovement, FundPool
from apps.finance.services import journal, ledger, lots
from apps.finance.services.context import POOL, Caller, find, hold_event, hold_pool, writing
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError

REFUNDABLE = (MovementKind.POOL_WITHDRAWAL.value, MovementKind.POOL_ALLOCATION_DEBIT.value)


def _require_refundable(caller: Caller, payment: FundMovement, amount_minor: int) -> None:
    legs = FundMovement.objects.filter(transfer_group_id=payment.transfer_group_id, fund_pool__isnull=False)
    if payment.kind not in REFUNDABLE or legs.count() != 1:
        raise ConflictError("Only a paid withdrawal or allocation can be refunded.")
    with caller.elevated():
        left = lots.refundable([payment.pk]).get(payment.pk)
    if left is None:
        raise ConflictError(
            "This was paid before the fund pools kept what their money cost, so it cannot be refunded. "
            "Record what came back as a deposit."
        )
    if left == 0:
        raise ConflictError("All of this payment has come back already.")
    if amount_minor > left:
        raise ConflictError("This refund is larger than what is left of the payment.")


def refund_payment(
    user: AppUser, pool_id: uuid.UUID, movement_id: uuid.UUID, *, amount_minor: int, reference: str, now: datetime
) -> FundPool:
    """Taking money back needs one person, as a deposit does. Movements never change, so what is left of the payment
    is safe to read once the pool is held. The allocation or withdrawal stays paid."""
    rules.check_amount(amount_minor)
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        payment = find(FundMovement.objects.filter(fund_pool_id=pool_id), movement_id, "Payment")
        paid_to = None
        if payment.allocation_id is not None:
            legs = FundMovement.objects.filter(transfer_group_id=payment.transfer_group_id, event_id__isnull=False)
            paid_to = legs.get()
            caller.authorize(Action.ALLOCATION_DISBURSE, event_id=paid_to.event_id)
            hold_event(paid_to.event_id, to_change=False)
        pool = hold_pool(pool_id)
        _require_refundable(caller, payment, amount_minor)
        pool.move(amount_minor, now)
        refund = ledger.record_refund(payment, paid_to, amount_minor, reference=reference.strip(), by=user, now=now)
        journal.count_refund(caller, payment, refund)
        caller.finish(
            decision,
            "finance.pool.refund",
            POOL,
            pool.pk,
            {
                "movement_id": str(refund.pk),
                "refunds_id": str(payment.pk),
                "amount_minor": amount_minor,
                "currency": pool.currency,
            },
        )
        return pool
