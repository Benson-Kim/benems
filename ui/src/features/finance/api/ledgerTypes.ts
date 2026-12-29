import type { AccountCategory, FiscalPeriodStatus, FunctionalExpenseClass, JournalSourceKind, LedgerCurrency, NetAssetClass, NormalBalance, VoucherStatus } from '../model/ledger'
import type { ChangeOptions, CursorPage, PersonRef, Ref, WholeList, WriteOptions } from './types'

export interface LedgerAccount extends Ref {
  code: string
  name: string
  account_type: AccountCategory
  normal_balance: NormalBalance
  parent_id: string | null
  net_asset_class: NetAssetClass
  functional_expense_class: FunctionalExpenseClass
  currency_lock: LedgerCurrency | null
  is_posting_allowed: boolean
  is_system_control: boolean
  /** Why it can be neither opened to entries nor closed to them; null when it can. */
  posting_refusal: string | null
}

export interface AccountInput {
  code: string
  name: string
  account_type: AccountCategory
  net_asset_class: NetAssetClass
  functional_expense_class: FunctionalExpenseClass
  currency_lock: LedgerCurrency | null
}

export interface AccountChanges {
  name?: string
  is_posting_allowed?: boolean
}

export interface PeriodStep {
  by: PersonRef
  at: string
}

export interface PeriodReopening extends Ref {
  fiscal_period_id: string
  reason: string
  hours: number
  requested_by: PersonRef
  requested_at: string
  approved_by: PersonRef | null
  approved_at: string | null
  expires_at: string | null
}

export interface FiscalPeriod extends Ref {
  fiscal_year_id: string
  number: number
  starts_on: string
  ends_on: string
  status: FiscalPeriodStatus
  takes_entries: boolean
  soft_closed: PeriodStep | null
  close_requested: PeriodStep | null
  hard_closed: PeriodStep | null
  reopen_expires_at: string | null
  reopen_requests: PeriodReopening[]
}

export interface FiscalYear extends Ref {
  name: string
  starts_on: string
  ends_on: string
  periods: FiscalPeriod[]
}

export interface EntryLine {
  account_id: string
  account_code: string
  account_name: string
  currency: LedgerCurrency
  debit_minor: number
  credit_minor: number
}

export interface PostedLine extends EntryLine {
  functional_debit_minor: number
  functional_credit_minor: number
  fx_rate_scaled: number
}

export interface Voucher extends Ref {
  description: string
  status: VoucherStatus
  fiscal_period_id: string | null
  accounting_date: string | null
  committee_id: string | null
  is_safeguarding_sealed: boolean
  reverses_batch_id: string | null
  batch_id: string | null
  lines: EntryLine[]
  prepared_by: PersonRef
  prepared_at: string
  submitted_at: string | null
  approved_by: PersonRef | null
  approved_at: string | null
  cancelled_by: PersonRef | null
  cancelled_at: string | null
  cancel_reason: string
}

export interface VoucherLineInput {
  account_id: string
  currency: LedgerCurrency
  debit_minor?: number
  credit_minor?: number
}

export interface VoucherInput {
  description: string
  fiscal_period_id: string
  accounting_date: string
  /** Sent only by people cleared for safeguarding: the server refuses it from anyone else. */
  is_safeguarding_sealed?: boolean
  lines: VoucherLineInput[]
}

export interface ReversalTarget {
  fiscal_period_id: string
  period_number: number
  period_starts_on: string
  period_ends_on: string
  accounting_date: string
}

/** Where an approver was shown that an entry is undone. The server refuses if that changed meanwhile. */
export type SeenTarget = Pick<ReversalTarget, 'fiscal_period_id' | 'accounting_date'>

export interface JournalEntry {
  id: string
  source_kind: JournalSourceKind
  description: string
  fiscal_period_id: string
  accounting_date: string
  committee_id: string | null
  is_safeguarding_sealed: boolean
  voucher_id: string | null
  reverses_batch_id: string | null
  reversed_by_batch_id: string | null
  /** A request to undo it that waits for approval. */
  reversal_voucher_id: string | null
  reversal_target: ReversalTarget | null
  reversal_refusal: string | null
  posted_by: PersonRef
  posted_at: string
  lines: PostedLine[]
}

/** Sums are text: a number would be rounded while it is read. */
export interface TrialBalanceRow {
  account_id: string
  account_code: string
  account_name: string
  currency: LedgerCurrency
  account_type: AccountCategory
  normal_balance: NormalBalance
  debit_minor: string
  credit_minor: string
  functional_debit_minor: string
  functional_credit_minor: string
}

export interface TrialBalance {
  as_of: string
  functional_currency: LedgerCurrency
  rows: TrialBalanceRow[]
  functional_debit_minor: string
  functional_credit_minor: string
  /** Because this person is not cleared for safeguarding. It says nothing about whether there are any. */
  leaves_out_sealed: boolean
}

export type PeriodMove = 'soft-close' | 'request-hard-close' | 'approve-hard-close'

export interface LedgerApi {
  listAccounts(signal?: AbortSignal): Promise<WholeList<LedgerAccount>>
  createAccount(input: AccountInput, options: WriteOptions): Promise<LedgerAccount>
  updateAccount(id: string, changes: AccountChanges, options: ChangeOptions): Promise<LedgerAccount>
  trialBalance(asOf: string, signal?: AbortSignal): Promise<TrialBalance>

  listYears(signal?: AbortSignal): Promise<WholeList<FiscalYear>>
  createYear(input: { name: string; starts_on: string }, options: WriteOptions): Promise<FiscalYear>
  movePeriod(id: string, move: PeriodMove, options: ChangeOptions): Promise<FiscalPeriod>
  askToReopen(periodId: string, input: { reason: string; hours: number }, options: WriteOptions): Promise<PeriodReopening>
  approveReopening(id: string, options: ChangeOptions): Promise<PeriodReopening>

  listVouchers(cursor: string | null, signal?: AbortSignal): Promise<CursorPage<Voucher>>
  createVoucher(input: VoucherInput, options: WriteOptions): Promise<Voucher>
  updateVoucher(id: string, input: VoucherInput, options: ChangeOptions): Promise<Voucher>
  submitVoucher(id: string, options: ChangeOptions): Promise<Voucher>
  approveVoucher(id: string, seen: SeenTarget | null, options: ChangeOptions): Promise<Voucher>
  cancelVoucher(id: string, reason: string, options: ChangeOptions): Promise<Voucher>

  listEntries(cursor: string | null, signal?: AbortSignal): Promise<CursorPage<JournalEntry>>
  getEntry(id: string, signal?: AbortSignal): Promise<JournalEntry>
  askToReverse(id: string, reason: string, options: WriteOptions): Promise<Voucher>
}
