import type { Allocation, BudgetLine, FinancialRecord, FundPool, PoolMovement, PoolRefund, PoolWithdrawal } from './api/types'

const current = { archived_at: null, archive_reason: '' }

export const amani = { id: 'person-1', name: 'Amani Test' }
export const baraka = { id: 'person-2', name: 'Baraka Test' }
export const chebet = { id: 'person-3', name: 'Chebet Test' }

export const aLine = (own: Partial<BudgetLine> = {}): BudgetLine => ({
  ...current,
  id: 'line-1',
  version: 2,
  event_id: 'event-1',
  category: 'TRAVEL',
  description: 'Bus hire',
  currency: 'KES',
  planned_minor: 500000,
  ...own,
})

export const aRecord = (own: Partial<FinancialRecord> = {}): FinancialRecord => ({
  ...current,
  id: 'record-1',
  version: 3,
  event_id: 'event-1',
  budget_line_id: 'line-1',
  kind: 'EXPENSE',
  description: 'Bus deposit',
  counterparty: 'Safari Buses',
  reference: 'INV-7',
  currency: 'KES',
  amount_minor: 200000,
  occurred_on: '2026-10-02',
  receipt_document_id: null,
  ...own,
})

export const anAllocation = (own: Partial<Allocation> = {}): Allocation => ({
  ...current,
  id: 'allocation-1',
  version: 4,
  event_id: 'event-1',
  budget_line_id: null,
  recipient: {
    kind: 'BENEFICIARY',
    beneficiary_id: 'student-1',
    merged_into_id: null,
    school_id: null,
    need_label: '',
    recipient_count: null,
    name: 'Wanja Test',
    code: 'KH-0001',
  },
  support_kind: 'SCHOLARSHIP',
  description: 'Second-year fees',
  currency: 'KES',
  amount_minor: 300000,
  status: 'DRAFT',
  drafted_by: [amani],
  approval: null,
  withdrawn_approval: null,
  payment: null,
  refunded_minor: 0,
  ...own,
})

export const aPool = (own: Partial<FundPool> = {}): FundPool => ({
  ...current,
  id: 'pool-1',
  version: 5,
  code: 'GENERAL',
  name: 'General fund',
  currency: 'KES',
  balance_minor: 1000000,
  ...own,
})

export const aPayment = (own: Partial<PoolMovement> = {}): PoolMovement => ({
  id: 'movement-1',
  transfer_group_id: 'group-1',
  kind: 'POOL_WITHDRAWAL',
  currency: 'KES',
  delta_minor: -400000,
  reference: 'TT-9',
  allocation_id: null,
  withdrawal_id: 'withdrawal-1',
  fx_transfer_id: null,
  refunds_id: null,
  refundable_minor: 400000,
  cost_basis: [],
  recorded_by: chebet,
  recorded_at: '2026-11-04T09:00:00Z',
  ...own,
})

export const aRefund = (own: Partial<PoolRefund> = {}): PoolRefund => ({
  id: 'refund-1',
  version: 7,
  fund_pool_id: 'pool-1',
  payment_id: 'movement-1',
  payment_kind: 'POOL_WITHDRAWAL',
  paid_minor: 400000,
  paid_at: '2026-11-04T09:00:00Z',
  currency: 'KES',
  amount_minor: 150000,
  reference: 'RF-1',
  status: 'WAITING',
  recorded_by: amani,
  recorded_at: '2026-11-05T09:00:00Z',
  confirmed_by: null,
  confirmed_at: null,
  movement_id: null,
  rejected_by: null,
  rejected_at: null,
  rejection_reason: '',
  ...own,
})

export const aWithdrawal = (own: Partial<PoolWithdrawal> = {}): PoolWithdrawal => ({
  id: 'withdrawal-1',
  version: 6,
  fund_pool_id: 'pool-1',
  currency: 'KES',
  amount_minor: 400000,
  purpose: 'Office rent',
  reference: '',
  status: 'PENDING',
  requested_by: amani,
  requested_at: '2026-11-02T09:00:00Z',
  decided_by: null,
  decided_at: null,
  decision_note: '',
  executed_by: null,
  executed_at: null,
  ...own,
})
