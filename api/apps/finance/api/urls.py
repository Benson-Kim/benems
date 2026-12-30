from __future__ import annotations

from apps.finance.api.views import allocations, budgets, exchange, fiscal_periods, journals, ledger_accounts, pools
from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route

_POOL = "finance/pools/{pool_id}"
_WITHDRAWAL = "finance/pool-withdrawals/{withdrawal_id}"
_REFUND = "finance/pool-refunds/{refund_id}"
_EVENT = "finance/events/{event_id}"
_LINE = "finance/budget-lines/{line_id}"
_RECORD = "finance/records/{record_id}"
_ALLOCATION = "finance/allocations/{allocation_id}"
_PERIOD = "finance/fiscal-periods/{period_id}"
_VOUCHER = "finance/journal-vouchers/{voucher_id}"
_TRANSFER = "finance/fx-transfers/{transfer_id}"
_BATCH = "finance/journal-batches/{batch_id}"

ROUTES: tuple[Route, ...] = (
    route("finance/pools", "fund-pools", GET=pools.list_pools, POST=pools.create_pool),
    route(_POOL, "fund-pool", PATCH=pools.update_pool),
    route(f"{_POOL}/archive", "fund-pool-archive", POST=pools.archive_pool),
    route(f"{_POOL}/restore", "fund-pool-restore", POST=pools.restore_pool),
    route(f"{_POOL}/deposits", "fund-pool-deposits", POST=pools.deposit),
    route(f"{_POOL}/movements", "fund-pool-movements", GET=pools.list_pool_movements),
    route(f"{_POOL}/movements/{{movement_id}}/refunds", "fund-pool-payment-refunds", POST=pools.record_refund),
    route(f"{_POOL}/refunds", "fund-pool-refunds", GET=pools.list_refunds),
    route(f"{_REFUND}/confirm", "fund-pool-refund-confirm", POST=pools.confirm_refund),
    route(f"{_REFUND}/reject", "fund-pool-refund-reject", POST=pools.reject_refund),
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
    route(
        "finance/accounts", "ledger-accounts", GET=ledger_accounts.list_accounts, POST=ledger_accounts.create_account
    ),
    route("finance/accounts/{account_id}", "ledger-account", PATCH=ledger_accounts.update_account),
    route("finance/trial-balance", "trial-balance", GET=ledger_accounts.trial_balance),
    route("finance/fiscal-years", "fiscal-years", GET=fiscal_periods.list_years, POST=fiscal_periods.create_year),
    route(f"{_PERIOD}/soft-close", "fiscal-period-soft-close", POST=fiscal_periods.soft_close),
    route(f"{_PERIOD}/request-hard-close", "fiscal-period-request-hard-close", POST=fiscal_periods.request_hard_close),
    route(f"{_PERIOD}/approve-hard-close", "fiscal-period-approve-hard-close", POST=fiscal_periods.approve_hard_close),
    route(f"{_PERIOD}/reopen-requests", "fiscal-period-reopen-requests", POST=fiscal_periods.request_reopen),
    route("finance/period-reopens/{request_id}/approve", "period-reopen-approve", POST=fiscal_periods.approve_reopen),
    route("finance/journal-vouchers", "journal-vouchers", GET=journals.list_vouchers, POST=journals.create_voucher),
    route(_VOUCHER, "journal-voucher", GET=journals.get_voucher, PATCH=journals.update_voucher),
    route(f"{_VOUCHER}/submit", "journal-voucher-submit", POST=journals.submit_voucher),
    route(f"{_VOUCHER}/approve", "journal-voucher-approve", POST=journals.approve_voucher),
    route(f"{_VOUCHER}/cancel", "journal-voucher-cancel", POST=journals.cancel_voucher),
    route("finance/journal-batches", "journal-batches", GET=journals.list_batches),
    route(_BATCH, "journal-batch", GET=journals.get_batch),
    route(f"{_BATCH}/reverse", "journal-batch-reverse", POST=journals.reverse_batch),
    route("finance/fx-quotes", "fx-quotes", GET=exchange.list_quotes, POST=exchange.record_quote),
    route("finance/fx-quotes/{quote_id}/approve", "fx-quote-approve", POST=exchange.approve_quote),
    route("finance/fx-quotes/{quote_id}/reject", "fx-quote-reject", POST=exchange.reject_quote),
    route("finance/fx-transfers", "fx-transfers", GET=exchange.list_transfers, POST=exchange.initiate_transfer),
    route(f"{_TRANSFER}/approve", "fx-transfer-approve", POST=exchange.approve_transfer),
    route(f"{_TRANSFER}/settle", "fx-transfer-settle", POST=exchange.settle_transfer),
    route(f"{_TRANSFER}/cancel", "fx-transfer-cancel", POST=exchange.cancel_transfer),
    route(f"{_POOL}/fx-lots", "fund-pool-fx-lots", GET=exchange.list_lots),
)
