import { addDays, formatDate, formatDateTime } from '@/lib/dates'
import type { FiscalPeriod, FiscalYear, PeriodReopening, ReversalTarget, Voucher } from '../api/ledgerTypes'
import type { Badge } from './enums'
import { balancesOf, moneyText, type VoucherStatus } from './ledger'
import type { Confirmation } from './viewModels'

const neutral = 'bg-surface-muted text-ink-soft'
const waiting = 'bg-warning/10 text-warning'
const good = 'bg-success/10 text-success'

export const voucherBadges: Record<VoucherStatus, Badge> = {
  DRAFT: { label: 'Draft', tone: neutral },
  PENDING_APPROVAL: { label: 'Awaiting approval', tone: waiting },
  POSTED: { label: 'In the ledger', tone: good },
  CANCELLED: { label: 'Cancelled', tone: neutral },
}

const isSame = (person: { id: string } | null | undefined, accountId: string) => accountId !== '' && person?.id.toLowerCase() === accountId.toLowerCase()

export const periodName = ({ number, starts_on, ends_on }: Pick<FiscalPeriod, 'number' | 'starts_on' | 'ends_on'>) =>
  number === 13 ? `Period 13, adjustments on ${formatDate(ends_on)}` : `Period ${number}, ${formatDate(starts_on)} to ${formatDate(ends_on)}`

/** Where a contra-entry goes, named in full so nobody approves it for the wrong month. */
export const targetText = (target: ReversalTarget) => {
  const name = periodName({ number: target.period_number, starts_on: target.period_starts_on, ends_on: target.period_ends_on })
  return `It is dated ${formatDate(target.accounting_date)}, in ${name.replace(/^P/, 'p')}.`
}

/** Words in the ledger outlive the person they name, because an entry never changes. */
export const NO_NAMES = 'Never name a student or graduate. This is kept for good.'

export const SEALED = 'Sealed for safeguarding'

const DAYS_TO_PREPARE = 45

/**
 * Money that moves today is only recorded while a month up to today is open, so people hear why it is refused, and
 * hear of the end of the last year while there is time to add one.
 */
export function recordingWarning(years: readonly FiscalYear[], today: string): string | null {
  const last = years.map((year) => year.ends_on).sort().at(-1)
  if (last === undefined) return 'There is no fiscal year yet, so no money can be recorded. Finance staff have to add one.'
  if (last < today) return `The last fiscal year ended on ${formatDate(last)}, so no money can be recorded. Finance staff have to add the next one.`
  const current = years.flatMap((year) => year.periods).find((p) => p.number !== 13 && p.starts_on <= today && today <= p.ends_on)
  if (!current) return `No fiscal year covers today, ${formatDate(today)}, so no money can be recorded. Finance staff have to add the year it belongs to.`
  if (!current.takes_entries) return `Period ${current.number}, which covers today, takes no daily entries. Until it is open again or the next one begins, no money can be recorded.`
  if (last > addDays(today, DAYS_TO_PREPARE)) return null
  return `The last fiscal year ends on ${formatDate(last)}. No money can be recorded after that until finance staff add the next one.`
}

export interface PeriodView {
  badge: Badge
  detail: string
  ownPart: string | null
  canSoftClose: boolean
  canAskToClose: boolean
  canCloseForGood: boolean
  canAskToReopen: boolean
  /** Requests this person may answer: nobody answers their own. */
  openable: PeriodReopening[]
}

export function periodView(period: FiscalPeriod, accountId: string, now: Date = new Date()): PeriodView {
  const { status, soft_closed: soft, close_requested: asked, hard_closed: hard, reopen_expires_at: until, reopen_requests: requests } = period
  const isMine = isSame(asked?.by, accountId)
  const steps = {
    canSoftClose: status === 'OPEN',
    canAskToClose: status === 'SOFT_CLOSE' && !isMine,
    canCloseForGood: status === 'SOFT_CLOSE' && asked !== null && !isMine,
    canAskToReopen: status !== 'OPEN',
    openable: requests.filter((r) => !isSame(r.requested_by, accountId)),
  }
  const waitingFor = requests.map((r) => `${r.requested_by.name} asked to open it for ${r.hours} hours: ${r.reason}`)
  const said = (...parts: (string | false | null | undefined)[]) => [...parts, ...waitingFor].filter(Boolean).join('. ')
  const mineToOpen = requests.some((r) => isSame(r.requested_by, accountId))

  if (status === 'HARD_CLOSED') {
    return {
      ...steps,
      badge: { label: 'Closed for good', tone: neutral },
      detail: said(hard && `Closed by ${hard.by.name}, ${formatDate(hard.at)}`),
      ownPart: mineToOpen ? 'You asked to open this, so someone else approves it.' : null,
    }
  }
  if (status === 'SOFT_CLOSE') {
    return {
      ...steps,
      badge: { label: 'Closed to daily entries', tone: waiting },
      detail: said(soft && `Closed by ${soft.by.name}, ${formatDate(soft.at)}`, asked && `${asked.by.name} asked to close it for good`),
      ownPart: isMine || mineToOpen ? 'You asked for the next step, so someone else approves it.' : null,
    }
  }
  if (until === null) return { ...steps, badge: { label: 'Open', tone: good }, detail: '', ownPart: null }
  const isOver = new Date(until) < now
  return {
    ...steps,
    badge: isOver ? { label: 'Time has run out', tone: waiting } : { label: 'Open again', tone: good },
    detail: isOver ? `It took entries until ${formatDateTime(until)}. Close it again.` : `It takes entries until ${formatDateTime(until)}.`,
    ownPart: null,
  }
}

export interface VoucherView {
  badge: Badge
  detail: string
  ownPart: string | null
  canEdit: boolean
  canSubmit: boolean
  canApprove: boolean
  canCancel: boolean
}

export function voucherView(voucher: Voucher, accountId: string): VoucherView {
  const { status, prepared_by: preparer, approved_by: approver, cancelled_by: canceller } = voucher
  const isMine = isSame(preparer, accountId)
  const prepared = `Prepared by ${preparer.name}`
  const settled = {
    DRAFT: prepared,
    PENDING_APPROVAL: prepared,
    POSTED: `${prepared}, approved by ${approver?.name ?? 'nobody on record'}`,
    CANCELLED: `${prepared}, cancelled by ${canceller?.name ?? 'nobody on record'}: ${voucher.cancel_reason}`,
  }
  return {
    badge: voucherBadges[status],
    detail: settled[status],
    ownPart: status === 'PENDING_APPROVAL' && isMine ? 'You prepared this, so someone else approves it.' : null,
    canEdit: status === 'DRAFT' && isMine,
    canSubmit: status === 'DRAFT' && isMine,
    canApprove: status === 'PENDING_APPROVAL' && !isMine,
    canCancel: status === 'DRAFT' || status === 'PENDING_APPROVAL',
  }
}

export const confirmSubmitVoucher = (v: Voucher): Confirmation => ({
  title: 'Send this voucher for approval?',
  consequence: `Nobody can change "${v.description}" once it is sent. ${v.is_safeguarding_sealed ? 'Another person cleared for safeguarding' : 'Another person'} approves it before it reaches the ledger.`,
  confirm: 'Send for approval',
})

const amountOf = (v: Voucher) =>
  balancesOf(v.lines)
    .map(({ currency, debit }) => moneyText(debit, currency))
    .join(' and ')

export const confirmApproveVoucher = (v: Voucher): Confirmation => ({
  title: `Post ${amountOf(v)} to the ledger?`,
  consequence: `"${v.description}" becomes a permanent entry dated ${v.accounting_date ? formatDate(v.accounting_date) : 'today'}. A mistake can only be undone with a second entry.${v.is_safeguarding_sealed ? ' It is sealed for safeguarding, so only people cleared for that see it.' : ''}`,
  confirm: 'Approve and post',
  permanent: true,
})

export const confirmCancelVoucher = (v: Voucher): Confirmation => ({
  title: 'Cancel this voucher?',
  consequence: `"${v.description}" is kept for the record and never reaches the ledger. It cannot be brought back.`,
  confirm: 'Cancel voucher',
  permanent: true,
  asks: 'Why it is cancelled',
  hint: NO_NAMES,
})

export const confirmSoftClose = (p: FiscalPeriod, today: string): Confirmation => ({
  title: `Close period ${p.number} to daily entries?`,
  consequence:
    p.ends_on < today
      ? 'Money recorded for these days from now on is counted in the next open period. Vouchers that finish this period are still taken.'
      : `This period runs until ${formatDate(p.ends_on)}. Once it is closed, no money can be recorded until the next one begins, or until two people open this one again.`,
  confirm: 'Close to daily entries',
})

export const confirmAskToClose = (p: FiscalPeriod): Confirmation => ({
  title: `Ask to close period ${p.number} for good?`,
  consequence: 'Another person has to approve this. The period keeps taking vouchers until they do.',
  confirm: 'Ask to close',
})

export const confirmCloseForGood = (p: FiscalPeriod): Confirmation => ({
  title: `Close period ${p.number} for good?`,
  consequence: 'It takes no entries of any kind after this. Opening it again takes two people and lasts for some hours only.',
  confirm: 'Close for good',
  permanent: true,
})

export const confirmOpenAgain = (p: FiscalPeriod, asked: PeriodReopening): Confirmation => ({
  title: `Open period ${p.number} again?`,
  consequence: `It takes entries of every kind for ${asked.hours} hours from now, which can change figures already reported. ${asked.requested_by.name} asked for this: ${asked.reason}`,
  confirm: `Open for ${asked.hours} hours`,
  permanent: true,
})
