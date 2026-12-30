const neutral = 'bg-surface-muted text-ink-soft'
const waiting = 'bg-warning/10 text-warning'
const good = 'bg-success/10 text-success'
const bad = 'bg-danger/10 text-danger'

export const budgetCategories = ['TRAVEL', 'ACCOMMODATION', 'MEALS', 'VENUE', 'MATERIALS', 'SUPPORT', 'OTHER'] as const
export type BudgetCategory = (typeof budgetCategories)[number]

export const recordKinds = ['EXPENSE', 'INCOME'] as const
export type RecordKind = (typeof recordKinds)[number]

export const recipientKinds = ['BENEFICIARY', 'SCHOOL', 'NEED'] as const
export type RecipientKind = (typeof recipientKinds)[number]

export const supportKinds = ['SCHOLARSHIP', 'SUPPORT'] as const
export type SupportKind = (typeof supportKinds)[number]

export type AllocationStatus = 'DRAFT' | 'APPROVED' | 'DISBURSED'
export type WithdrawalStatus = 'PENDING' | 'APPROVED' | 'REJECTED' | 'EXECUTED' | 'CANCELLED'
export type RefundStatus = 'WAITING' | 'CONFIRMED' | 'REJECTED'
export type MovementKind = 'POOL_DEPOSIT' | 'POOL_WITHDRAWAL' | 'POOL_ALLOCATION_DEBIT' | 'ALLOCATION_DISBURSEMENT' | 'POOL_REFUND' | 'ALLOCATION_REFUND' | 'FX_TRANSFER_OUT' | 'FX_TRANSFER_IN'

/** A code as words: "ACCOMMODATION" is shown as "Accommodation". */
export const wordsOf = (code: string) => code.charAt(0) + code.slice(1).toLowerCase().replaceAll('_', ' ')

export const recipientKindLabel: Record<RecipientKind, string> = {
  BENEFICIARY: 'College student',
  SCHOOL: 'School, as a count of students',
  NEED: 'Need, as a count of people',
}

export interface Badge {
  label: string
  tone: string
}

export const allocationBadges: Record<AllocationStatus | 'SENT_BACK', Badge> = {
  DRAFT: { label: 'Draft', tone: neutral },
  SENT_BACK: { label: 'Sent back', tone: waiting },
  APPROVED: { label: 'Approved', tone: good },
  DISBURSED: { label: 'Paid', tone: good },
}

export const withdrawalBadges: Record<WithdrawalStatus, Badge> = {
  PENDING: { label: 'Awaiting a decision', tone: waiting },
  APPROVED: { label: 'Approved, not paid', tone: waiting },
  REJECTED: { label: 'Rejected', tone: bad },
  EXECUTED: { label: 'Paid out', tone: good },
  CANCELLED: { label: 'Cancelled', tone: neutral },
}

export const refundBadges: Record<RefundStatus, Badge> = {
  WAITING: { label: 'Waits to be confirmed', tone: waiting },
  CONFIRMED: { label: 'Back in the pool', tone: good },
  REJECTED: { label: 'Turned down', tone: bad },
}

export const movementLabels: Record<MovementKind, string> = {
  POOL_DEPOSIT: 'Deposit',
  POOL_WITHDRAWAL: 'Withdrawal',
  POOL_ALLOCATION_DEBIT: 'Allocation paid',
  ALLOCATION_DISBURSEMENT: 'Allocation paid',
  POOL_REFUND: 'Money that came back',
  ALLOCATION_REFUND: 'Money that came back',
  FX_TRANSFER_OUT: 'Sent to another currency',
  FX_TRANSFER_IN: 'Received from another currency',
}
