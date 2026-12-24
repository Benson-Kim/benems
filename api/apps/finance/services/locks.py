"""The only place finance locks rows. Every caller locks in one order, so two transactions that touch the same
records wait for each other and never deadlock: the person's account, fund pools, budget lines, allocations,
events, each by id."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from django.db import connection
from django.db.models import Model

from apps.finance.models import EventBudgetLine, FundPool, MissionAllocation
from apps.identity.models import AppUser
from apps.missions.models import ProgrammeEvent
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.services.acting import elevated, hold_accounts


@dataclass(frozen=True, slots=True)
class Held:
    pools: dict[uuid.UUID, FundPool]
    lines: dict[uuid.UUID, EventBudgetLine]
    allocations: dict[uuid.UUID, MissionAllocation]
    events: dict[uuid.UUID, ProgrammeEvent]

    def pool_of(self, line: EventBudgetLine) -> FundPool | None:
        return self.pools[line.fund_pool_id] if line.fund_pool_id else None


def _lock[M: Model](model: type[M], ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, M]:
    wanted = set(ids)
    if not wanted:
        return {}
    rows = model._default_manager.select_for_update(no_key=True).filter(pk__in=wanted).order_by("pk")
    found = {row.pk: row for row in rows}
    if len(found) != len(wanted):
        raise NotFoundError()
    return found


def _delay_ledger_checks() -> None:
    """Balances and the movement that explains them are written one after the other.

    An audit entry runs every delayed check at once for the rest of its transaction, so a second change in the
    same transaction would be refused between its two writes. Its own audit entry checks it again.
    """
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                "SET CONSTRAINTS finance_pool_ledger, finance_line_ledger, finance_movement_ledger, "
                "finance_allocation_ledger DEFERRED"
            )


def lock_finance(
    user: AppUser,
    *,
    pools: Iterable[uuid.UUID] = (),
    lines: Iterable[uuid.UUID] = (),
    allocations: Iterable[uuid.UUID] = (),
) -> Held:
    """Lock the named rows with everything they draw on: an allocation's line, a line's pool, and the event of
    each line. Call it after authorizing; the locks reach rows the person may not change directly.

    Which pool and line to lock comes from a read without locks, so both are compared again once held.
    """
    _delay_ledger_checks()
    hold_accounts(user)
    with elevated(user):
        allocation_ids, line_ids, pool_ids = set(allocations), set(lines), set(pools)
        line_ids |= set(
            MissionAllocation.objects.filter(pk__in=allocation_ids).values_list("budget_line_id", flat=True)
        )
        drawn_on = EventBudgetLine.objects.filter(pk__in=line_ids, fund_pool__isnull=False)
        pool_ids |= {pool_id for pool_id in drawn_on.values_list("fund_pool_id", flat=True) if pool_id}
        held_pools = _lock(FundPool, pool_ids)
        held_lines = _lock(EventBudgetLine, line_ids)
        held_allocations = _lock(MissionAllocation, allocation_ids)
        held_events = _lock(ProgrammeEvent, {line.event_id for line in held_lines.values()})
    moved = any(line.fund_pool_id and line.fund_pool_id not in held_pools for line in held_lines.values()) or any(
        allocation.budget_line_id not in held_lines for allocation in held_allocations.values()
    )
    if moved:
        raise ConflictError("This record changed while your request was running. Load it again.")
    return Held(held_pools, held_lines, held_allocations, held_events)
