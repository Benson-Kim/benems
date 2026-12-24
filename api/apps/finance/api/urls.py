from __future__ import annotations

from apps.finance.api.views import allocations, budget_lines, pools
from apps.identity.api.routing import Route
from apps.platform.api.compose import api_route

ROUTES: tuple[Route, ...] = (
    api_route("fund-pools", "fund-pools", GET=pools.list_pools, POST=pools.create_pool),
    api_route("fund-pools/{pool_id}", "fund-pool", GET=pools.get_pool, PATCH=pools.update_pool),
    api_route("fund-pools/{pool_id}/adjustments", "fund-pool-adjustments", POST=pools.adjust_pool),
    api_route("fund-pools/{pool_id}/movements", "fund-pool-movements", GET=pools.list_movements),
    api_route(
        "events/{event_id}/budget-lines",
        "event-budget-lines",
        GET=budget_lines.list_lines,
        POST=budget_lines.create_line,
    ),
    api_route("budget-lines/{line_id}", "budget-line", GET=budget_lines.get_line, PATCH=budget_lines.update_line),
    api_route("budget-lines/{line_id}/funding", "budget-line-funding", POST=budget_lines.fund_line),
    api_route(
        "events/{event_id}/allocations",
        "event-allocations",
        GET=allocations.list_allocations,
        POST=allocations.create_allocation,
    ),
    api_route(
        "allocations/{allocation_id}", "allocation", GET=allocations.get_allocation, PATCH=allocations.update_allocation
    ),
    api_route("allocations/{allocation_id}/approve", "allocation-approve", POST=allocations.approve_allocation),
    api_route("allocations/{allocation_id}/pay", "allocation-pay", POST=allocations.pay_allocation),
    api_route("allocations/{allocation_id}/reverse", "allocation-reverse", POST=allocations.reverse_allocation),
    api_route("allocations/{allocation_id}/discard", "allocation-discard", POST=allocations.discard_allocation),
)
