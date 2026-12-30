import type { StoredFile } from '@/lib/records/files'
import type { Currency } from '@/lib/money'
import type {
  AllocationStatus,
  BudgetCategory,
  MovementKind,
  RecipientKind,
  RecordKind,
  RefundStatus,
  SupportKind,
  WithdrawalStatus,
} from '../model/enums'

export interface CursorPage<T> {
  items: T[]
  next_cursor: string | null
}

/** Everything on one event, read page by page. `isPartial` when there was more than the reader would load. */
export interface WholeList<T> {
  items: T[]
  isPartial: boolean
}

export interface WriteOptions {
  key: string
}

export interface ChangeOptions extends WriteOptions {
  version: number
}

export interface Ref {
  id: string
  version: number
}

export interface PersonRef {
  id: string
  name: string
}

interface Archivable extends Ref {
  archived_at: string | null
  archive_reason: string
}

export interface BudgetLine extends Archivable {
  event_id: string
  category: BudgetCategory
  description: string
  currency: Currency
  planned_minor: number
}

export interface BudgetLineInput {
  category: BudgetCategory
  description: string
  currency: Currency
  planned_minor: number
}

export interface FinancialRecord extends Archivable {
  event_id: string
  budget_line_id: string | null
  kind: RecordKind
  description: string
  counterparty: string
  reference: string
  currency: Currency
  amount_minor: number
  occurred_on: string
  receipt_document_id: string | null
}

export interface FinancialRecordInput {
  kind: RecordKind
  description: string
  counterparty: string
  reference: string
  currency: Currency
  amount_minor: number
  occurred_on: string
  budget_line_id: string | null
}

export type FinancialRecordChanges = Partial<FinancialRecordInput> & { receipt_document_id?: string }

export interface AllocationRecipientInput {
  kind: RecipientKind
  beneficiary_id: string | null
  school_id: string | null
  need_label: string | null
  recipient_count: number | null
}

export interface AllocationRecipient {
  kind: RecipientKind
  beneficiary_id: string | null
  /** The record kept when the student's record was merged into another. */
  merged_into_id: string | null
  school_id: string | null
  need_label: string
  recipient_count: number | null
  name: string
  code: string
}

export interface AllocationStep {
  by: PersonRef
  at: string
}

export interface Allocation extends Archivable {
  event_id: string
  budget_line_id: string | null
  recipient: AllocationRecipient
  support_kind: SupportKind
  description: string
  currency: Currency
  amount_minor: number
  status: AllocationStatus
  drafted_by: PersonRef[]
  approval: AllocationStep | null
  withdrawn_approval: (AllocationStep & { reason: string }) | null
  payment: (AllocationStep & { reference: string }) | null
  /** How much has come back since it was paid. */
  refunded_minor: number
}

export interface AllocationInput {
  recipient: AllocationRecipientInput
  support_kind: SupportKind
  description: string
  currency: Currency
  amount_minor: number
  budget_line_id: string | null
}

export interface FundPool extends Archivable {
  code: string
  name: string
  currency: Currency
  balance_minor: number
}

export interface FundPoolInput {
  code: string
  name: string
  currency: Currency
}

export interface DepositInput {
  amount_minor: number
  reference: string
}

export interface RefundInput {
  amount_minor: number
  reference: string
}

/** Money somebody says came back from a payment. It counts once a second person has confirmed it. */
export interface PoolRefund extends Ref {
  fund_pool_id: string
  /** The movement that paid the money. */
  payment_id: string
  payment_kind: MovementKind
  paid_minor: number
  paid_at: string
  currency: Currency
  amount_minor: number
  reference: string
  status: RefundStatus
  recorded_by: PersonRef
  recorded_at: string
  confirmed_by: PersonRef | null
  confirmed_at: string | null
  /** The movement that brought the money back, once confirmed. */
  movement_id: string | null
  rejected_by: PersonRef | null
  rejected_at: string | null
  rejection_reason: string
}

export interface PoolWithdrawal extends Ref {
  fund_pool_id: string
  currency: Currency
  amount_minor: number
  purpose: string
  reference: string
  status: WithdrawalStatus
  requested_by: PersonRef
  requested_at: string
  /** Whoever approved or rejected it. */
  decided_by: PersonRef | null
  decided_at: string | null
  decision_note: string
  executed_by: PersonRef | null
  executed_at: string | null
}

export interface WithdrawalInput {
  amount_minor: number
  purpose: string
  reference: string
}

/** What part of a payment cost in the currency its money came from. */
export interface CostBasis {
  origin_currency: Currency
  origin_basis_minor: number
  functional_kes_minor: number
}

export interface PoolMovement {
  id: string
  transfer_group_id: string
  kind: MovementKind
  currency: Currency
  delta_minor: number
  reference: string
  allocation_id: string | null
  withdrawal_id: string | null
  fx_transfer_id: string | null
  /** For a refund, the movement that paid the money. */
  refunds_id: string | null
  /** How much of this payment can still come back, less what waits. Zero for anything else. */
  refundable_minor: number
  cost_basis: CostBasis[]
  recorded_by: PersonRef
  recorded_at: string
}

export type ReceiptFile = StoredFile

export interface Choice {
  id: string
  name: string
  detail: string
}

export interface ChoiceList {
  choices: Choice[]
  isPartial: boolean
}

export interface FinanceApi {
  /** Whether this store keeps money for the event at all. */
  keepsEvent: (eventId: string) => boolean

  listLines: (eventId: string, archived: boolean, signal?: AbortSignal) => Promise<WholeList<BudgetLine>>
  createLine: (eventId: string, input: BudgetLineInput, options: WriteOptions) => Promise<BudgetLine>
  updateLine: (id: string, changes: Partial<BudgetLineInput>, options: ChangeOptions) => Promise<BudgetLine>
  archiveLine: (id: string, reason: string, options: ChangeOptions) => Promise<BudgetLine>
  restoreLine: (id: string, options: ChangeOptions) => Promise<BudgetLine>
  deleteLine: (id: string, options: ChangeOptions) => Promise<void>

  listRecords: (eventId: string, archived: boolean, signal?: AbortSignal) => Promise<WholeList<FinancialRecord>>
  createRecord: (eventId: string, input: FinancialRecordInput, options: WriteOptions) => Promise<FinancialRecord>
  updateRecord: (id: string, changes: FinancialRecordChanges, options: ChangeOptions) => Promise<FinancialRecord>
  archiveRecord: (id: string, reason: string, options: ChangeOptions) => Promise<FinancialRecord>
  restoreRecord: (id: string, options: ChangeOptions) => Promise<FinancialRecord>

  addReceipt: (eventId: string, fileName: string, options: WriteOptions) => Promise<ReceiptFile>
  sendReceipt: (id: string, file: File, signal?: AbortSignal) => Promise<ReceiptFile>
  getReceipt: (id: string, signal?: AbortSignal) => Promise<ReceiptFile>
  openReceipt: (id: string) => Promise<void>

  listAllocations: (eventId: string, archived: boolean, signal?: AbortSignal) => Promise<WholeList<Allocation>>
  createAllocation: (eventId: string, input: AllocationInput, options: WriteOptions) => Promise<Allocation>
  updateAllocation: (id: string, changes: Partial<AllocationInput>, options: ChangeOptions) => Promise<Allocation>
  approveAllocation: (id: string, options: ChangeOptions) => Promise<Allocation>
  withdrawApproval: (id: string, reason: string, options: ChangeOptions) => Promise<Allocation>
  disburseAllocation: (id: string, input: { fund_pool_id: string; reference: string }, options: ChangeOptions) => Promise<Allocation>
  archiveAllocation: (id: string, reason: string, options: ChangeOptions) => Promise<Allocation>
  restoreAllocation: (id: string, options: ChangeOptions) => Promise<Allocation>
  deleteAllocation: (id: string, options: ChangeOptions) => Promise<void>
  listStudentChoices: (search: string, signal?: AbortSignal) => Promise<ChoiceList>
  listSchoolChoices: (signal?: AbortSignal) => Promise<ChoiceList>

  listPools: (archived: boolean, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<FundPool>>
  createPool: (input: FundPoolInput, options: WriteOptions) => Promise<FundPool>
  updatePool: (id: string, changes: Partial<Pick<FundPoolInput, 'code' | 'name'>>, options: ChangeOptions) => Promise<FundPool>
  archivePool: (id: string, reason: string, options: ChangeOptions) => Promise<FundPool>
  restorePool: (id: string, options: ChangeOptions) => Promise<FundPool>
  deposit: (id: string, input: DepositInput, options: WriteOptions) => Promise<FundPool>
  listRefunds: (poolId: string, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<PoolRefund>>
  recordRefund: (poolId: string, movementId: string, input: RefundInput, options: WriteOptions) => Promise<PoolRefund>
  confirmRefund: (id: string, options: ChangeOptions) => Promise<PoolRefund>
  rejectRefund: (id: string, reason: string, options: ChangeOptions) => Promise<PoolRefund>
  listMovements: (poolId: string, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<PoolMovement>>
  listWithdrawals: (poolId: string, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<PoolWithdrawal>>
  requestWithdrawal: (poolId: string, input: WithdrawalInput, options: WriteOptions) => Promise<PoolWithdrawal>
  approveWithdrawal: (id: string, note: string, options: ChangeOptions) => Promise<PoolWithdrawal>
  rejectWithdrawal: (id: string, note: string, options: ChangeOptions) => Promise<PoolWithdrawal>
  executeWithdrawal: (id: string, options: ChangeOptions) => Promise<PoolWithdrawal>
}
