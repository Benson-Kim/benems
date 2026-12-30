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
from apps.finance.domain.enums import AllocationStatus, BudgetCategory, MovementKind, WithdrawalStatus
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
    lock_budgets,
    lock_encumbrance,
    lock_line,
    lock_lines,
    lock_pool,
    of_own_committees,
    open_lines,
)
from apps.finance.services.context import check_totals_at_the_end
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.records import VersionGuard
from apps.workspaces.models import CommitteeWorkspace
from apps.workspaces.services.locks import Caller, hold_working

LINE_WHAT = "Budget line"
WHAT = "Reservation"
GROUP_CLOSED = "The working group was closed after its mandate ended"


@dataclass(frozen=True, slots=True)
class Commitment:
    fund_pool_id: uuid.UUID
    source_type: EncumbranceSourceType
    # None when the record is kept outside this system.
    source_id: uuid.UUID | None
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
        source_id=commitment.source_id or uuid.uuid4(),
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
    if commitment.source_id is None:
        return False
    return BudgetEncumbrance.objects.filter(
        budget_line_id=line_id,
        fund_pool_id=commitment.fund_pool_id,
        source_type=commitment.source_type.value,
        source_id=commitment.source_id,
        remaining_minor__gt=0,
    ).exists()


def _require_its_allocation(allocation_id: uuid.UUID | None, line_id: uuid.UUID) -> None:
    """A payment finds what was reserved for it by the allocation and the line, so nothing else would ever use it."""
    unpaid = MissionAllocation.objects.exclude(status=AllocationStatus.DISBURSED.value).filter(
        budget_line__governance_line_id=line_id, archived_at__isnull=True
    )
    if allocation_id is None or not unpaid.filter(pk=allocation_id).exists():
        raise ValidationError("Name an unpaid allocation that is charged to this budget line.")


def encumber(user: AppUser, line_id: uuid.UUID, commitment: Commitment, *, now: datetime) -> BudgetEncumbrance:
    rules.check_amount(commitment.amount_minor)
    with changing(user, now) as caller:
        seen = found(open_lines(caller).select_related("budget"), line_id, LINE_WHAT)
        workspace, decision = as_treasurer(caller, seen.budget.workspace_id)
        # Held, so the committee cannot close while this is being reserved
        workspace = hold_working(caller, workspace.pk)
        if (
            commitment.source_type is EncumbranceSourceType.SAFEGUARDING_CASE
            and not workspace.is_safeguarding_compartment
        ):
            raise ValidationError("Only a safeguarding committee commits money for a safeguarding case.")
        with caller.elevated():
            pool = lock_pool(commitment.fund_pool_id)
            budget, line = lock_line(seen.budget_id, line_id)
            # A payment holds the line too, so what is unpaid here stays so until this is reserved
            if commitment.source_type is EncumbranceSourceType.MISSION_ALLOCATION:
                _require_its_allocation(commitment.source_id, line_id)
            if _is_taken(commitment, line.pk):
                raise ConflictError("Money is already reserved for this. Give that back before reserving again.")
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


def settle_reservations(caller: Caller, workspace: CommitteeWorkspace) -> dict[str, list[str]]:
    """Once a committee is closed nothing uses up what it reserved, so none of it may be left.

    Its treasurer gives it back first. The seats of a group end with its mandate, so nobody there can, and closing
    the group gives it back instead. Call with system rights, holding the committee."""
    rows = BudgetEncumbrance.objects.filter(budget_line__budget__workspace=workspace, remaining_minor__gt=0)
    held = list(rows.order_by("pk").values_list("pk", "fund_pool_id", "budget_line_id", "budget_line__budget_id"))
    if not held:
        return {}
    if not workspace.has_ended(caller.now):
        raise ConflictError("This committee still has money reserved. Its treasurer has to give it back first.")
    check_totals_at_the_end()
    pools = {pool_id: lock_pool(pool_id) for pool_id in sorted({row[1] for row in held})}
    lock_budgets(*{row[3] for row in held})
    lines = lock_lines(*{row[2] for row in held})
    given_back = []
    for encumbrance_id, pool_id, line_id, _ in held:
        encumbrance = lock_encumbrance(encumbrance_id)
        # A payment may have used it up before the pool was held
        if rest := encumbrance.remaining_minor:
            _let_go(caller.user, pools[pool_id], lines[line_id], encumbrance, rest, GROUP_CLOSED, caller.now)
            given_back.append(str(encumbrance_id))
    return {"released_reservations": given_back}


# --- Paying ---------------------------------------------------------------------------------------


def pay_allocation(
    user: AppUser, pool: FundPool, allocation: MissionAllocation, now: datetime
) -> BudgetEncumbrance | None:
    """Take an allocation's money out of its pool, and count it against the committee's ceiling its event line names.

    Uses what was reserved for it. Nothing reserved means it is reserved and spent at once, so the ceiling still
    holds. Returns what it used, if a ceiling counts it. Call with system rights, holding the pool, the event line and
    the allocation."""
    amount = allocation.amount_minor
    event_line = allocation.budget_line
    if event_line is None or event_line.governance_line_id is None:
        _require_nothing_reserved_elsewhere(allocation, pool, None)
        category = BudgetCategory(event_line.category) if event_line else None
        require_allowed(pool, Spending(None, category, rules.local_day(now)), amount, is_overhead=False)
        pool.move(-amount, now)
        return None
    ceiling_id = event_line.governance_line_id
    budget_id = BudgetLine.objects.values_list("budget_id", flat=True).get(pk=ceiling_id)
    budget, line = lock_line(budget_id, ceiling_id)
    _require_nothing_reserved_elsewhere(allocation, pool, ceiling_id)
    # The committee's line may name another category than what the event spends it on, and a donor's condition is
    # about what is bought
    bought = Spending(budget.workspace_id, BudgetCategory(event_line.category), rules.local_day(now))
    pool.restriction.require_allows(bought)
    encumbrance = _reserved_for(allocation, pool, line)
    if encumbrance is None:
        commitment = Commitment(
            pool.pk, EncumbranceSourceType.MISSION_ALLOCATION, allocation.pk, "Mission allocation", amount
        )
        encumbrance = _reserve(user, pool, budget, line, commitment, now)
    elif encumbrance.remaining_minor < amount:
        raise ConflictError("Less is reserved for this allocation than it pays. Give that back and reserve it again.")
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
    return encumbrance


def _require_nothing_reserved_elsewhere(
    allocation: MissionAllocation, pool: FundPool, ceiling_id: uuid.UUID | None
) -> None:
    """The money would otherwise leave this pool while the same amount stays reserved in another, or under a line the
    allocation has left."""
    held = BudgetEncumbrance.objects.filter(
        source_type=EncumbranceSourceType.MISSION_ALLOCATION.value, source_id=allocation.pk, remaining_minor__gt=0
    )
    if held.exclude(fund_pool=pool, budget_line_id=ceiling_id).exists():
        raise ConflictError(
            "Money is reserved for this allocation from another pool or under another line. Pay it from there, or have "
            "it given back first. The committee's treasurer does that, or closing the group once its mandate has ended."
        )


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
