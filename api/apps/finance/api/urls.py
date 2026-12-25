from __future__ import annotations

from apps.finance.api.views import allocations, budgets, pools
from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route

_POOL = "finance/pools/{pool_id}"
_WITHDRAWAL = "finance/pool-withdrawals/{withdrawal_id}"
_EVENT = "finance/events/{event_id}"
_LINE = "finance/budget-lines/{line_id}"
_RECORD = "finance/records/{record_id}"
_ALLOCATION = "finance/allocations/{allocation_id}"

ROUTES: tuple[Route, ...] = (
    route("finance/pools", "fund-pools", GET=pools.list_pools, POST=pools.create_pool),
    route(_POOL, "fund-pool", PATCH=pools.update_pool),
    route(f"{_POOL}/archive", "fund-pool-archive", POST=pools.archive_pool),
    route(f"{_POOL}/restore", "fund-pool-restore", POST=pools.restore_pool),
    route(f"{_POOL}/deposits", "fund-pool-deposits", POST=pools.deposit),
    route(f"{_POOL}/movements", "fund-pool-movements", GET=pools.list_pool_movements),
    route(f"{_POOL}/withdrawals", "fund-pool-withdrawals", GET=pools.list_withdrawals, POST=pools.request_withdrawal),
    route(f"{_WITHDRAWAL}/approve", "fund-pool-withdrawal-approve", POST=pools.approve_withdrawal),
    route(f"{_WITHDRAWAL}/reject", "fund-pool-withdrawal-reject", POST=pools.reject_withdrawal),
    route(f"{_WITHDRAWAL}/execute", "fund-pool-withdrawal-execute", POST=pools.execute_withdrawal),
    route(f"{_EVENT}/budget-lines", "event-budget-lines", GET=budgets.list_lines, POST=budgets.create_line),
    route(_LINE, "event-budget-line", PATCH=budgets.update_line, DELETE=budgets.delete_line),
    route(f"{_LINE}/archive", "event-budget-line-archive", POST=budgets.archive_line),
    route(f"{_LINE}/restore", "event-budget-line-restore", POST=budgets.restore_line),
    route(f"{_EVENT}/records", "event-financial-records", GET=budgets.list_records, POST=budgets.create_record),
    route(_RECORD, "financial-record", PATCH=budgets.update_record),
    route(f"{_RECORD}/archive", "financial-record-archive", POST=budgets.archive_record),
    route(f"{_RECORD}/restore", "financial-record-restore", POST=budgets.restore_record),
    route(f"{_EVENT}/movements", "event-fund-movements", GET=budgets.list_event_movements),
    route(
        f"{_EVENT}/allocations",
        "event-allocations",
        GET=allocations.list_allocations,
        POST=allocations.create_allocation,
    ),
    route(_ALLOCATION, "allocation", PATCH=allocations.update_allocation, DELETE=allocations.delete_allocation),
    route(f"{_ALLOCATION}/approve", "allocation-approve", POST=allocations.approve_allocation),
    route(f"{_ALLOCATION}/withdraw-approval", "allocation-withdraw-approval", POST=allocations.withdraw_approval),
    route(f"{_ALLOCATION}/disburse", "allocation-disburse", POST=allocations.disburse_allocation),
    route(f"{_ALLOCATION}/archive", "allocation-archive", POST=allocations.archive_allocation),
    route(f"{_ALLOCATION}/restore", "allocation-restore", POST=allocations.restore_allocation),
)
