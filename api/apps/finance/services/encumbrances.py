"""Money promised under a budget line, out of one pool, until it is paid or let go.

The pool, the budget and the line are held in that order, so any number of people can commit money at once: they wait
for each other and never overdraw.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db.models import F, Q, Sum

from apps.finance.domain import rules
from apps.finance.domain.budget_governance import EncumbranceEventKind, EncumbranceSourceType, Spending
from apps.finance.domain.enums import BudgetCategory, MovementKind, WithdrawalStatus
from apps.finance.domain.errors import InsufficientFundsError, PoolRestrictionError
from apps.finance.models import (
    Budget,
    BudgetEncumbrance,
    BudgetLine,
    EncumbranceEvent,
    FundMovement,
    FundPool,
    FundPoolWithdrawal,
    MissionAllocation,
)
from apps.finance.services.budget_context import (
    ENCUMBRANCE,
    as_treasurer,
    changing,
    found,
    lock_encumbrance,
    lock_line,
    lock_pool,
    of_own_committees,
    open_lines,
)
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.records import VersionGuard
from apps.workspaces.services.locks import Caller, require_working

LINE_WHAT = "Budget line"
WHAT = "Encumbrance"


@dataclass(frozen=True, slots=True)
class Commitment:
    fund_pool_id: uuid.UUID
    source_type: EncumbranceSourceType
    source_id: uuid.UUID
    description: str
    amount_minor: int


# --- What a pool's conditions allow. Needs system rights, with the pool held ----------------------


def _overhead_used(pool: FundPool) -> int:
    """What was promised or paid for running costs. A withdrawal pays for nothing a budget names, so it counts."""
    on_lines = BudgetEncumbrance.objects.filter(fund_pool=pool, budget_line__is_admin_overhead=True).aggregate(
        total=Sum(F("remaining_minor") + F("disbursed_minor"))
    )["total"]
    taken = FundPoolWithdrawal.objects.filter(fund_pool=pool, status=WithdrawalStatus.EXECUTED.value).aggregate(
        total=Sum("amount_minor")
    )["total"]
    return int(on_lines or 0) + int(taken or 0)


def require_allowed(pool: FundPool, use: Spending, amount_minor: int, *, is_overhead: bool) -> None:
    pool.restriction.require_allows(use)
    if is_overhead:
        _require_overhead(pool, adding_minor=amount_minor)


def _require_overhead(pool: FundPool, *, adding_minor: int = 0, leaving_minor: int = 0) -> None:
    """Money exchanged into another pool takes its share of the limit along, or each pool it passes would allow that
    share again."""
    restriction = pool.restriction
    if restriction.max_admin_overhead_bps is None:
        return
    counted = Q(delta_minor__gt=0) | Q(kind=MovementKind.FX_TRANSFER_OUT.value)
    received = FundMovement.objects.filter(counted, fund_pool=pool).aggregate(total=Sum("delta_minor"))["total"]
    restriction.require_overhead(
        overhead_minor=_overhead_used(pool) + adding_minor, received_minor=int(received or 0) - leaving_minor
    )


def require_conditions_kept(source: FundPool, dest: FundPool, amount_minor: int) -> None:
    """Before money moves between pools. Call with system rights, holding both."""
    if not source.restriction.may_move_into(dest.restriction):
        raise PoolRestrictionError("This money came with conditions that the other pool does not keep.")
    _require_overhead(source, leaving_minor=amount_minor)


# --- Promising and letting go ---------------------------------------------------------------------


def _reserve(
    user: AppUser, pool: FundPool, budget: Budget, line: BudgetLine, commitment: Commitment, now: datetime
) -> BudgetEncumbrance:
    budget.require_spendable(now)
    if pool.currency != line.currency:
        raise ConflictError(f"This line is in {line.currency}. Choose a pool that holds {line.currency}.")
    use = Spending(budget.workspace_id, BudgetCategory(line.category), rules.local_day(now))
    require_allowed(pool, use, commitment.amount_minor, is_overhead=line.is_admin_overhead)
    line.reserve(commitment.amount_minor, now)
    pool.reserve(commitment.amount_minor, now)
    encumbrance = BudgetEncumbrance.objects.create(
        budget_line=line,
        fund_pool=pool,
        currency=line.currency,
        source_type=commitment.source_type.value,
        source_id=commitment.source_id,
        description=commitment.description,
        original_minor=commitment.amount_minor,
        remaining_minor=commitment.amount_minor,
        created_by=user,
        created_at=now,
        updated_at=now,
    )
    _record(encumbrance, EncumbranceEventKind.RESERVED, commitment.amount_minor, "", user, now)
    return encumbrance


def _record(
    encumbrance: BudgetEncumbrance,
    kind: EncumbranceEventKind,
    amount_minor: int,
    reason: str,
    user: AppUser,
    now: datetime,
) -> None:
    EncumbranceEvent.objects.create(
        encumbrance=encumbrance,
        kind=kind.value,
        amount_minor=amount_minor,
        reason=reason,
        recorded_by=user,
        recorded_at=now,
    )


def _is_taken(commitment: Commitment, line_id: uuid.UUID) -> bool:
    return BudgetEncumbrance.objects.filter(
        budget_line_id=line_id,
        fund_pool_id=commitment.fund_pool_id,
        source_type=commitment.source_type.value,
        source_id=commitment.source_id,
        remaining_minor__gt=0,
    ).exists()


def encumber(user: AppUser, line_id: uuid.UUID, commitment: Commitment, *, now: datetime) -> BudgetEncumbrance:
    rules.check_amount(commitment.amount_minor)
    with changing(user, now) as caller:
        seen = found(open_lines(caller).select_related("budget"), line_id, LINE_WHAT)
        workspace, decision = as_treasurer(caller, seen.budget.workspace_id)
        require_working(workspace, now)
        if (
            commitment.source_type is EncumbranceSourceType.SAFEGUARDING_CASE
            and not workspace.is_safeguarding_compartment
        ):
            raise ValidationError("Only a safeguarding committee commits money for a safeguarding case.")
        with caller.elevated():
            pool = lock_pool(commitment.fund_pool_id)
            budget, line = lock_line(seen.budget_id, line_id)
            if _is_taken(commitment, line.pk):
                raise ConflictError("Money is already reserved for this. Release that before reserving again.")
            try:
                encumbrance = _reserve(caller.user, pool, budget, line, commitment, now)
            except InsufficientFundsError:
                # What a pool holds is for the keepers of the funds to know.
                raise InsufficientFundsError() from None
        caller.finish(
            decision,
            "finance.encumbrance.reserve",
            ENCUMBRANCE,
            encumbrance.pk,
            workspace,
            {
                "line_id": str(line.pk),
                "pool_id": str(pool.pk),
                "source_type": commitment.source_type.value,
                "amount_minor": commitment.amount_minor,
                "currency": line.currency,
            },
        )
        return encumbrance


def find_encumbrance(caller: Caller, encumbrance_id: uuid.UUID) -> BudgetEncumbrance:
    rows = BudgetEncumbrance.objects.filter(of_own_committees(caller, "budget_line__budget__workspace"))
    return found(rows.select_related("budget_line__budget"), encumbrance_id, WHAT)


def release(
    user: AppUser,
    encumbrance_id: uuid.UUID,
    *,
    amount_minor: int,
    reason: str,
    expected: VersionGuard,
    now: datetime,
) -> BudgetEncumbrance:
    """Give back money that will not be spent. Possible after the budget has ended, since it only frees money."""
    with changing(user, now) as caller:
        seen = find_encumbrance(caller, encumbrance_id)
        workspace, decision = as_treasurer(caller, seen.budget_line.budget.workspace_id)
        with caller.elevated():
            pool = lock_pool(seen.fund_pool_id)
            _, line = lock_line(seen.budget_line.budget_id, seen.budget_line_id)
            encumbrance = lock_encumbrance(encumbrance_id)
            expected.check(encumbrance.version)
            _let_go(caller.user, pool, line, encumbrance, amount_minor, reason.strip(), now)
        caller.finish(
            decision,
            "finance.encumbrance.release",
            ENCUMBRANCE,
            encumbrance.pk,
            workspace,
            {"amount_minor": amount_minor, "remaining_minor": encumbrance.remaining_minor},
        )
        return encumbrance


def _let_go(
    user: AppUser,
    pool: FundPool,
    line: BudgetLine,
    encumbrance: BudgetEncumbrance,
    amount_minor: int,
    reason: str,
    now: datetime,
) -> None:
    encumbrance.take(EncumbranceEventKind.RELEASED, amount_minor, now)
    line.free(amount_minor, now)
    pool.free(amount_minor, now)
    _record(encumbrance, EncumbranceEventKind.RELEASED, amount_minor, reason, user, now)


# --- Paying ---------------------------------------------------------------------------------------


def pay_allocation(user: AppUser, pool: FundPool, allocation: MissionAllocation, now: datetime) -> None:
    """Take an allocation's money out of its pool, and count it against the committee's ceiling its event line names.

    Uses what was reserved for it. Nothing reserved means it is reserved and spent at once, so the ceiling still
    holds. Call with system rights, holding the pool, the event line and the allocation."""
    amount = allocation.amount_minor
    event_line = allocation.budget_line
    ceiling_id = event_line.governance_line_id if event_line else None
    if ceiling_id is None:
        category = BudgetCategory(event_line.category) if event_line else None
        require_allowed(pool, Spending(None, category, rules.local_day(now)), amount, is_overhead=False)
        pool.move(-amount, now)
        return
    budget_id = BudgetLine.objects.values_list("budget_id", flat=True).get(pk=ceiling_id)
    budget, line = lock_line(budget_id, ceiling_id)
    encumbrance = _reserved_for(allocation, pool, line)
    if encumbrance is None:
        commitment = Commitment(
            pool.pk, EncumbranceSourceType.MISSION_ALLOCATION, allocation.pk, "Mission allocation", amount
        )
        encumbrance = _reserve(user, pool, budget, line, commitment, now)
    elif encumbrance.remaining_minor < amount:
        raise ConflictError("Less is reserved for this allocation than it pays. Release that and reserve it again.")
    else:
        use = Spending(budget.workspace_id, BudgetCategory(line.category), rules.local_day(now))
        require_allowed(pool, use, 0, is_overhead=line.is_admin_overhead)
    encumbrance.take(EncumbranceEventKind.DISBURSED, amount, now)
    line.spend_reserved(amount, now)
    pool.pay_reserved(amount, now)
    _record(encumbrance, EncumbranceEventKind.DISBURSED, amount, "", user, now)
    if encumbrance.remaining_minor:
        rest = encumbrance.remaining_minor
        _let_go(user, pool, line, encumbrance, rest, "More was reserved than the allocation paid", now)


def _reserved_for(allocation: MissionAllocation, pool: FundPool, line: BudgetLine) -> BudgetEncumbrance | None:
    encumbrance_id = (
        BudgetEncumbrance.objects.filter(
            source_type=EncumbranceSourceType.MISSION_ALLOCATION.value,
            source_id=allocation.pk,
            fund_pool=pool,
            budget_line=line,
            remaining_minor__gt=0,
        )
        .values_list("pk", flat=True)
        .first()
    )
    return lock_encumbrance(encumbrance_id) if encumbrance_id is not None else None
