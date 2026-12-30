"""Money taken out of a pool for something other than an allocation: one person asks, another decides, a third
pays."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.finance.domain import rules
from apps.finance.domain.budget_governance import Spending
from apps.finance.domain.enums import WithdrawalStatus
from apps.finance.models import FundPoolWithdrawal
from apps.finance.services import journal, ledger
from apps.finance.services.context import (
    WITHDRAWAL,
    Caller,
    People,
    find,
    hold_pool,
    lock,
    require_unmoved,
    writing,
)
from apps.finance.services.encumbrances import require_allowed
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.identity.services.custody import refuse_own_appointee, require_independent, require_still_trusted
from apps.platform.domain.errors import ConflictError
from apps.platform.records import VersionGuard

WHAT = "Withdrawal"


def request_withdrawal(
    user: AppUser, pool_id: uuid.UUID, *, amount_minor: int, purpose: str, reference: str, now: datetime
) -> FundPoolWithdrawal:
    """Asking sets nothing aside: the balance is checked when the money is paid."""
    rules.check_amount(amount_minor)
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_WITHDRAW_REQUEST)
        pool = hold_pool(pool_id)
        pool.require_active()
        withdrawal = FundPoolWithdrawal.objects.create(
            fund_pool=pool,
            currency=pool.currency,
            amount_minor=amount_minor,
            purpose=purpose.strip(),
            reference=reference.strip(),
            requested_by=user,
            created_at=now,
            updated_at=now,
        )
        caller.finish(
            decision,
            "finance.withdrawal.request",
            WITHDRAWAL,
            withdrawal.pk,
            {"pool_id": str(pool.pk), "amount_minor": amount_minor, "currency": pool.currency},
        )
        return withdrawal


def _people_on(withdrawal_id: uuid.UUID) -> People:
    def people() -> list[uuid.UUID]:
        row = find(FundPoolWithdrawal.objects.all(), withdrawal_id, WHAT)
        return [person for person in (row.requested_by_id, row.approved_by_id) if person is not None]

    return people


def _held(withdrawal_id: uuid.UUID, expected: VersionGuard) -> FundPoolWithdrawal:
    seen = find(FundPoolWithdrawal.objects.all(), withdrawal_id, WHAT)
    pool = hold_pool(seen.fund_pool_id)
    withdrawal = lock(FundPoolWithdrawal, withdrawal_id, WHAT)
    require_unmoved(seen, withdrawal, "requested_by_id", "approved_by_id")
    expected.check(withdrawal.version)
    withdrawal.fund_pool = pool
    return withdrawal


def _require_trusted(caller: Caller, *people: uuid.UUID) -> list[AppUser]:
    held = [caller.colleague(person) for person in people]
    for person in held:
        require_still_trusted(person)
    return held


def approve_withdrawal(
    user: AppUser, withdrawal_id: uuid.UUID, *, note: str, expected: VersionGuard, now: datetime
) -> FundPoolWithdrawal:
    with writing(user, now, people=_people_on(withdrawal_id)) as caller:
        caller.authorize(Action.FINANCE_POOL_WITHDRAW_APPROVE)
        withdrawal = _held(withdrawal_id, expected)
        decision = caller.authorize(Action.FINANCE_POOL_WITHDRAW_APPROVE, disallow=[withdrawal.requested_by_id])
        withdrawal.fund_pool.require_active()
        [requester] = _require_trusted(caller, withdrawal.requested_by_id)
        require_independent(
            user,
            Action.FINANCE_POOL_WITHDRAW_APPROVE,
            requester,
            Action.FINANCE_POOL_WITHDRAW_REQUEST,
            now=now,
        )
        withdrawal.decide(WithdrawalStatus.APPROVED, user, note.strip(), now)
        caller.finish(decision, "finance.withdrawal.approve", WITHDRAWAL, withdrawal.pk, {})
        return withdrawal


def reject_withdrawal(
    user: AppUser, withdrawal_id: uuid.UUID, *, note: str, expected: VersionGuard, now: datetime
) -> FundPoolWithdrawal:
    """Stopping a payment needs a second person, but not an independent one: it takes nothing from the pool."""
    with writing(user, now, people=_people_on(withdrawal_id)) as caller:
        caller.authorize(Action.FINANCE_POOL_WITHDRAW_APPROVE)
        withdrawal = _held(withdrawal_id, expected)
        decision = caller.authorize(Action.FINANCE_POOL_WITHDRAW_APPROVE, disallow=[withdrawal.requested_by_id])
        before = withdrawal.status
        withdrawal.decide(WithdrawalStatus.REJECTED, user, note.strip(), now)
        caller.finish(decision, "finance.withdrawal.reject", WITHDRAWAL, withdrawal.pk, {"from_status": before})
        return withdrawal


def execute_withdrawal(
    user: AppUser, withdrawal_id: uuid.UUID, *, expected: VersionGuard, now: datetime
) -> FundPoolWithdrawal:
    with writing(user, now, people=_people_on(withdrawal_id)) as caller:
        caller.authorize(Action.FINANCE_POOL_MANAGE)
        withdrawal = _held(withdrawal_id, expected)
        rules.move_withdrawal(WithdrawalStatus(withdrawal.status), WithdrawalStatus.EXECUTED)
        if withdrawal.approved_by_id is None:
            raise ConflictError("This withdrawal needs an approval before it is paid.")
        decision = caller.authorize(
            Action.FINANCE_POOL_MANAGE, disallow=[withdrawal.requested_by_id, withdrawal.approved_by_id]
        )
        requester, approver = _require_trusted(caller, withdrawal.requested_by_id, withdrawal.approved_by_id)
        for person, step in (
            (requester, Action.FINANCE_POOL_WITHDRAW_REQUEST),
            (approver, Action.FINANCE_POOL_WITHDRAW_APPROVE),
        ):
            refuse_own_appointee(user, person, Action.FINANCE_POOL_MANAGE, now=now, second_action=step)
        with caller.elevated():
            use = Spending(None, None, rules.local_day(now))
            require_allowed(withdrawal.fund_pool, use, withdrawal.amount_minor, is_overhead=True)
        withdrawal.fund_pool.move(-withdrawal.amount_minor, now)
        withdrawal.pay_out(user, now)
        movement = ledger.record_withdrawal(withdrawal, by=user, now=now)
        journal.count_movement(caller, movement)
        caller.finish(
            decision,
            "finance.withdrawal.execute",
            WITHDRAWAL,
            withdrawal.pk,
            {
                "pool_id": str(withdrawal.fund_pool_id),
                "movement_id": str(movement.pk),
                "amount_minor": withdrawal.amount_minor,
                "currency": withdrawal.currency,
            },
        )
        return withdrawal
