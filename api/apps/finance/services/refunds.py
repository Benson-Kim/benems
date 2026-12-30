"""Money that comes back from a payment a fund pool made, whole or in part: one person records it, and a second finds
it on the bank statement and confirms it. Nothing moves before that."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.finance.domain import rules
from apps.finance.domain.enums import MovementKind
from apps.finance.models import FundMovement, FundPool, FundPoolRefund
from apps.finance.services import journal, ledger, lots
from apps.finance.services.context import (
    REFUND,
    Caller,
    find,
    hold_event,
    hold_pool,
    lock_for_ledger,
    require_unmoved,
    writing,
)
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.identity.services.custody import require_independent, require_still_trusted
from apps.platform.domain.errors import ConflictError
from apps.platform.records import VersionGuard

WHAT = "Refund"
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
        raise ConflictError("All of this payment has come back already or waits to be confirmed.")
    if amount_minor > left:
        raise ConflictError("This refund is larger than what is left of the payment.")


def _event_leg(caller: Caller, payment: FundMovement) -> FundMovement | None:
    """The leg on the event an allocation was paid to, for someone who may pay allocations there."""
    if payment.allocation_id is None:
        return None
    leg = FundMovement.objects.get(transfer_group_id=payment.transfer_group_id, event_id__isnull=False)
    caller.authorize(Action.ALLOCATION_DISBURSE, event_id=leg.event_id)
    return leg


def record_refund(
    user: AppUser, pool_id: uuid.UUID, movement_id: uuid.UUID, *, amount_minor: int, reference: str, now: datetime
) -> FundPoolRefund:
    """What waits counts as gone from the payment, so the same money is not recorded twice. Movements never change, so
    what is left is safe to read once the pool is held."""
    rules.check_amount(amount_minor)
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        payment = find(FundMovement.objects.filter(fund_pool_id=pool_id), movement_id, "Payment")
        _event_leg(caller, payment)
        pool = hold_pool(pool_id)
        pool.require_active()
        _require_refundable(caller, payment, amount_minor)
        with caller.elevated():
            refund = FundPoolRefund.objects.create(
                fund_pool=pool,
                payment=payment,
                amount_minor=amount_minor,
                reference=reference.strip(),
                recorded_by=user,
                created_at=now,
                updated_at=now,
            )
        caller.finish(
            decision,
            "finance.refund.record",
            REFUND,
            refund.pk,
            {
                "pool_id": str(pool.pk),
                "payment_id": str(payment.pk),
                "amount_minor": amount_minor,
                "currency": pool.currency,
            },
        )
        return refund


def _held(caller: Caller, seen: FundPoolRefund, expected: VersionGuard) -> tuple[FundPoolRefund, FundPool]:
    pool = hold_pool(seen.fund_pool_id)
    refund = lock_for_ledger(caller, FundPoolRefund, seen.pk, WHAT)
    require_unmoved(seen, refund, "recorded_by_id")
    expected.check(refund.version)
    refund.require_waiting()
    return refund, pool


def confirm_refund(user: AppUser, refund_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> FundPoolRefund:
    """The allocation or withdrawal stays paid."""
    recorded = FundPoolRefund.objects.filter(pk=refund_id).values_list("recorded_by_id", flat=True)
    with writing(user, now, people=lambda: list(recorded)) as caller:
        caller.authorize(Action.FINANCE_POOL_WITHDRAW_APPROVE)
        seen = find(FundPoolRefund.objects.select_related("payment"), refund_id, WHAT)
        payment = seen.payment
        paid_to = _event_leg(caller, payment)
        if paid_to is not None and paid_to.event_id is not None:
            hold_event(paid_to.event_id, to_change=False)
        refund, pool = _held(caller, seen, expected)
        decision = caller.authorize(Action.FINANCE_POOL_WITHDRAW_APPROVE, disallow=[refund.recorded_by_id])
        recorder = caller.colleague(refund.recorded_by_id)
        require_still_trusted(recorder)
        require_independent(user, Action.FINANCE_POOL_WITHDRAW_APPROVE, recorder, Action.FINANCE_POOL_MANAGE, now=now)
        pool.move(refund.amount_minor, now)
        movement = ledger.record_refund(
            payment, paid_to, refund.amount_minor, reference=refund.reference, by=user, now=now
        )
        with caller.elevated():
            refund.confirm(movement, user, now)
        journal.count_refund(caller, payment, movement)
        caller.finish(
            decision,
            "finance.refund.confirm",
            REFUND,
            refund.pk,
            {
                "pool_id": str(pool.pk),
                "movement_id": str(movement.pk),
                "payment_id": str(payment.pk),
                "amount_minor": refund.amount_minor,
                "currency": pool.currency,
            },
        )
        return refund


def reject_refund(
    user: AppUser, refund_id: uuid.UUID, reason: str, *, expected: VersionGuard, now: datetime
) -> FundPoolRefund:
    """Whoever recorded it may turn it down as well: no money has moved."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        refund, _ = _held(caller, find(FundPoolRefund.objects.all(), refund_id, WHAT), expected)
        with caller.elevated():
            refund.reject(user, reason.strip(), now)
        caller.finish(decision, "finance.refund.reject", REFUND, refund.pk, {})
        return refund
