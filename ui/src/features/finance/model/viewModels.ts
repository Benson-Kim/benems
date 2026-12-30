import { formatDate } from '@/lib/dates'
import { formatMoney } from '@/lib/money'
import type { Allocation, BudgetLine, FinancialRecord, FundPool, PersonRef, PoolRefund, PoolWithdrawal } from '../api/types'
import { allocationBadges, type Badge } from './enums'

/** What a step does, said before it is taken. */
export interface Confirmation {
  readonly title: string
  readonly consequence: string
  readonly confirm: string
  readonly permanent?: boolean
  /** The label of the text the step asks for. Without one, nothing is asked. */
  readonly asks?: string
  readonly hint?: string
  readonly optional?: boolean
}

const listed = (people: readonly PersonRef[]) => {
  const names = people.map((p) => p.name)
  return names.length < 2 ? (names[0] ?? 'nobody on record') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`
}

const isOneOf = (people: readonly (PersonRef | null)[], accountId: string) =>
  accountId !== '' && people.some((p) => p?.id.toLowerCase() === accountId.toLowerCase())

export interface AllocationView {
  badge: Badge
  detail: string
  /** Why this person cannot take the next step, when the reason is their own part in it. */
  ownPart: string | null
}

/** Nobody approves what they drafted, and nobody pays what they drafted or approved. */
export function allocationView(a: Allocation, accountId: string): AllocationView {
  if (a.payment) {
    const reference = a.payment.reference ? `, reference ${a.payment.reference}` : ''
    return { badge: allocationBadges.DISBURSED, detail: `Paid by ${a.payment.by.name}, ${formatDate(a.payment.at)}${reference}`, ownPart: null }
  }
  const drafted = `Drafted by ${listed(a.drafted_by)}`
  const isDrafter = isOneOf(a.drafted_by, accountId)
  if (a.approval) {
    const isApprover = isOneOf([a.approval.by], accountId)
    return {
      badge: allocationBadges.APPROVED,
      detail: `Approved by ${a.approval.by.name}, ${formatDate(a.approval.at)}. ${drafted}`,
      ownPart: isDrafter || isApprover ? 'You drafted or approved this, so someone else pays it.' : null,
    }
  }
  const back = a.withdrawn_approval
  const sentBack = back ? `Approval withdrawn by ${back.by.name}, ${formatDate(back.at)}: ${back.reason}. ` : ''
  return {
    badge: back ? allocationBadges.SENT_BACK : allocationBadges.DRAFT,
    detail: `${sentBack}${drafted}`,
    ownPart: isDrafter ? 'You drafted or changed this, so someone else approves it.' : null,
  }
}

export function recipientDetail({ recipient: to }: Allocation): string {
  if (to.kind === 'BENEFICIARY') return to.merged_into_id ? `${to.code}, record since merged` : to.code
  const people = to.recipient_count ?? 0
  if (to.kind === 'SCHOOL') return `${people} ${people === 1 ? 'student' : 'students'}`
  return `${people} ${people === 1 ? 'person' : 'people'}`
}

export interface WithdrawalView {
  detail: string
  canApprove: boolean
  canReject: boolean
  canPay: boolean
  ownPart: string | null
}

/** One person asks, another decides. Whoever pays it out is neither of them. */
export function withdrawalView(w: PoolWithdrawal, accountId: string): WithdrawalView {
  const isRequester = isOneOf([w.requested_by], accountId)
  const asked = `Asked for by ${w.requested_by.name}, ${formatDate(w.requested_at)}`
  const note = w.decision_note ? `: ${w.decision_note}` : ''
  const decided = w.decided_by && w.decided_at ? ` by ${w.decided_by.name}, ${formatDate(w.decided_at)}${note}` : ''
  switch (w.status) {
    case 'PENDING':
      return {
        detail: asked,
        canApprove: !isRequester,
        canReject: !isRequester,
        canPay: false,
        ownPart: isRequester ? 'You asked for this, so someone else decides it.' : null,
      }
    case 'APPROVED': {
      const hadPart = isRequester || isOneOf([w.decided_by], accountId)
      return {
        detail: `${asked}. Approved${decided}`,
        canApprove: false,
        canReject: !isRequester,
        canPay: !hadPart,
        ownPart: hadPart ? 'You asked for or approved this, so someone else pays it out.' : null,
      }
    }
    case 'REJECTED':
      return { detail: `${asked}. Rejected${decided}`, canApprove: false, canReject: false, canPay: false, ownPart: null }
    case 'EXECUTED':
      return {
        detail: `${asked}. Approved${decided}. Paid out by ${w.executed_by?.name ?? 'nobody on record'}${w.executed_at ? `, ${formatDate(w.executed_at)}` : ''}`,
        canApprove: false,
        canReject: false,
        canPay: false,
        ownPart: null,
      }
    case 'CANCELLED':
      return { detail: asked, canApprove: false, canReject: false, canPay: false, ownPart: null }
  }
}

export interface RefundView {
  payment: string
  detail: string
  canConfirm: boolean
  canReject: boolean
  ownPart: string | null
}

/** Whoever recorded a refund may take it back, and somebody else confirms it. */
export function refundView(r: PoolRefund, accountId: string): RefundView {
  const waits = r.status === 'WAITING'
  const isRecorder = isOneOf([r.recorded_by], accountId)
  const what = r.payment_kind === 'POOL_WITHDRAWAL' ? 'Withdrawal' : 'Allocation'
  const confirmed = r.confirmed_by && r.confirmed_at ? `. Confirmed by ${r.confirmed_by.name}, ${formatDate(r.confirmed_at)}` : ''
  const rejected = r.rejected_by && r.rejected_at ? `. Turned down by ${r.rejected_by.name}, ${formatDate(r.rejected_at)}: ${r.rejection_reason}` : ''
  return {
    payment: `${what} of ${formatMoney(r.paid_minor, r.currency)}, paid ${formatDate(r.paid_at)}`,
    detail: `Recorded by ${r.recorded_by.name}, ${formatDate(r.recorded_at)}${confirmed}${rejected}`,
    canConfirm: waits && !isRecorder,
    canReject: waits,
    ownPart: waits && isRecorder ? 'You recorded this, so someone else confirms it.' : null,
  }
}

const amountOf = (row: { amount_minor: number; currency: Parameters<typeof formatMoney>[1] }) => formatMoney(row.amount_minor, row.currency)

const archiving = (name: string, effect: string): Confirmation => ({
  title: `Archive ${name}?`,
  consequence: `${effect} Find it under Archived, where it can be restored.`,
  confirm: 'Archive',
  asks: 'Reason',
})

export const confirmArchiveLine = (l: BudgetLine) => archiving(l.description, 'It leaves the budget and its totals.')
export const confirmArchiveRecord = (r: FinancialRecord) => archiving(r.description, `${amountOf(r)} leaves this event's totals.`)
export const confirmArchiveAllocation = (a: Allocation) => archiving(a.description, `${amountOf(a)} for ${a.recipient.name} leaves the totals.`)
export const confirmArchivePool = (p: FundPool) => archiving(p.name, 'It takes no more deposits or payments.')

const restoring = (name: string, effect: string): Confirmation => ({ title: `Restore ${name}?`, consequence: effect, confirm: 'Restore' })

export const confirmRestoreLine = (l: BudgetLine) => restoring(l.description, 'It counts in the budget and its totals again.')
export const confirmRestoreRecord = (r: FinancialRecord) => restoring(r.description, `${amountOf(r)} counts in this event's totals again.`)
export const confirmRestoreAllocation = (a: Allocation) =>
  restoring(a.description, 'It returns as a draft. Someone who did not draft it has to approve it before it can be paid.')
export const confirmRestorePool = (p: FundPool) => restoring(p.name, 'It takes deposits and payments again.')

const deleting = (name: string): Confirmation => ({
  title: `Delete ${name} for good?`,
  consequence: 'It is removed from the records. This cannot be undone.',
  confirm: 'Delete',
  permanent: true,
})

export const confirmDeleteLine = (l: BudgetLine) => deleting(l.description)
export const confirmDeleteAllocation = (a: Allocation) => deleting(a.description)

export const confirmApproveAllocation = (a: Allocation): Confirmation => ({
  title: 'Approve this allocation?',
  consequence: `${amountOf(a)} for ${a.recipient.name} can then be paid by someone who neither drafted nor approved it.`,
  confirm: 'Approve',
})

export const confirmWithdrawApproval = (a: Allocation): Confirmation => ({
  title: 'Send this allocation back?',
  consequence: `${a.description} goes back to a draft and cannot be paid until someone who did not draft it approves it again.`,
  confirm: 'Send back',
  asks: 'Reason',
})

export const confirmApproveWithdrawal = (w: PoolWithdrawal): Confirmation => ({
  title: 'Approve this withdrawal?',
  consequence: `${amountOf(w)} for ${w.purpose} can then be paid out by a third person. The balance changes only when it is paid out.`,
  confirm: 'Approve',
  asks: 'Note, if there is something to add',
  optional: true,
})

export const confirmRejectWithdrawal = (w: PoolWithdrawal): Confirmation => ({
  title: 'Reject this withdrawal?',
  consequence: `${amountOf(w)} for ${w.purpose} will not be paid out. This cannot be changed: a new request is needed instead.`,
  confirm: 'Reject',
  permanent: true,
  asks: 'Reason',
})

export const confirmConfirmRefund = (r: PoolRefund): Confirmation => ({
  title: `Confirm that ${amountOf(r)} came back?`,
  consequence: `Find it on the bank statement first${r.reference ? `, under ${r.reference}` : ''}. It is added to the pool now. The ledger keeps it for good, so it cannot be undone.`,
  confirm: 'Confirm refund',
  permanent: true,
})

export const confirmRejectRefund = (r: PoolRefund): Confirmation => ({
  title: 'Turn this refund down?',
  consequence: `${amountOf(r)} is not added to the pool. This cannot be changed: if the money does arrive, the refund is recorded again.`,
  confirm: 'Turn down',
  permanent: true,
  asks: 'Reason',
})

export const confirmPayWithdrawal = (w: PoolWithdrawal): Confirmation => ({
  title: `Pay out ${amountOf(w)}?`,
  consequence: `It leaves the pool now, for ${w.purpose}. The ledger keeps it for good, so it cannot be undone.`,
  confirm: 'Pay out',
  permanent: true,
})
