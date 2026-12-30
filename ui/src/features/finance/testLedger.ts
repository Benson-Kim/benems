import type { FiscalPeriod, JournalEntry, LedgerAccount, PeriodReopening, Voucher } from './api/ledgerTypes'

export const ME = { id: 'a-1', name: 'Ada Example' }
export const OTHER = { id: 'a-2', name: 'Ben Example' }

export const aPeriod = (extra: Partial<FiscalPeriod> = {}): FiscalPeriod => ({
  id: 'p-3',
  version: 1,
  fiscal_year_id: 'y-1',
  number: 3,
  starts_on: '2026-03-01',
  ends_on: '2026-03-31',
  status: 'OPEN',
  takes_entries: true,
  soft_closed: null,
  close_requested: null,
  hard_closed: null,
  reopen_expires_at: null,
  reopen_requests: [],
  ...extra,
})

export const aReopening = (extra: Partial<PeriodReopening> = {}): PeriodReopening => ({
  id: 'r-1',
  version: 1,
  fiscal_period_id: 'p-3',
  reason: 'Late invoice',
  hours: 48,
  requested_by: ME,
  requested_at: '2026-04-03T08:00:00Z',
  approved_by: null,
  approved_at: null,
  expires_at: null,
  ...extra,
})

export const anAccount = (extra: Partial<LedgerAccount> = {}): LedgerAccount => ({
  id: 'fees',
  version: 1,
  code: '5810',
  name: 'Bank charges',
  account_type: 'EXPENSE',
  normal_balance: 'DEBIT',
  parent_id: null,
  net_asset_class: 'NOT_APPLICABLE',
  functional_expense_class: 'MANAGEMENT_AND_GENERAL',
  currency_lock: null,
  is_posting_allowed: true,
  is_system_control: false,
  posting_refusal: null,
  ...extra,
})

const fees = { account_id: 'fees', account_code: '5810', account_name: 'Bank charges', currency: 'KES', debit_minor: 90_000, credit_minor: 0 } as const
const owed = { account_id: 'owed', account_code: '2010', account_name: 'Accounts payable', currency: 'KES', debit_minor: 0, credit_minor: 90_000 } as const

export const aVoucher = (extra: Partial<Voucher> = {}): Voucher => ({
  id: 'v-1',
  version: 1,
  description: 'Bank fees for March',
  status: 'DRAFT',
  fiscal_period_id: 'p-3',
  accounting_date: '2026-03-31',
  committee_id: null,
  is_safeguarding_sealed: false,
  reverses_batch_id: null,
  batch_id: null,
  lines: [fees, owed],
  prepared_by: ME,
  prepared_at: '2026-03-31T08:00:00Z',
  submitted_at: null,
  approved_by: null,
  approved_at: null,
  cancelled_by: null,
  cancelled_at: null,
  cancel_reason: '',
  ...extra,
})

export const anEntry = (extra: Partial<JournalEntry> = {}): JournalEntry => ({
  id: 'e-1',
  source_kind: 'MANUAL_VOUCHER',
  description: 'Bank fees for March',
  fiscal_period_id: 'p-3',
  accounting_date: '2026-03-31',
  committee_id: null,
  is_safeguarding_sealed: false,
  voucher_id: 'v-1',
  reverses_batch_id: null,
  reversed_by_batch_id: null,
  reversal_voucher_id: null,
  reversal_target: { fiscal_period_id: 'p-4', period_number: 4, period_starts_on: '2026-04-01', period_ends_on: '2026-04-30', accounting_date: '2026-04-01' },
  reversal_refusal: null,
  posted_by: OTHER,
  posted_at: '2026-04-01T08:00:00Z',
  lines: [
    { ...fees, functional_debit_minor: 90_000, functional_credit_minor: 0, fx_rate_scaled: 100_000_000 },
    { ...owed, functional_debit_minor: 0, functional_credit_minor: 90_000, fx_rate_scaled: 100_000_000 },
  ],
  ...extra,
})
