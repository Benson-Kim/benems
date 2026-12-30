import { AccessBudgetExceededError, StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'

export type FailureKind = 'stale' | 'closed' | 'overtaken' | 'step-up' | 'busy' | 'rule' | 'unknown'

export interface Failure {
  readonly kind: FailureKind
  readonly message: string
}

/** What to say when a record moved on or is not there. Each kind of record has its own. */
export interface FailureWords {
  readonly stale: string
  readonly closed: string
}

const words = (record: string): FailureWords => ({
  stale: `This ${record} changed while you had it open, so nothing was saved. Check the latest details, then try again.`,
  closed: `This ${record} is no longer open to you. It may have been removed, or your access may have changed.`,
})

export const LINE_WORDS = words('budget line')
export const RECORD_WORDS = words('record')
export const ALLOCATION_WORDS = words('allocation')
export const POOL_WORDS = words('fund pool')
export const WITHDRAWAL_WORDS = words('withdrawal')
export const REFUND_WORDS = words('refund')
export const ACCOUNT_WORDS = words('account')
export const PERIOD_WORDS = words('fiscal period')
export const VOUCHER_WORDS = words('voucher')
export const RATE_WORDS = words('exchange rate')
export const TRANSFER_WORDS = words('transfer')

const BUSY_CODES: ReadonlySet<string> = new Set(['rate_limited', 'rate_limit_exceeded', 'too_many_requests'])
// The message says what happened, and what is on screen no longer matches it.
const OVERTAKEN_CODES: ReadonlySet<string> = new Set(['exchange_rate_replaced', 'exchange_rate_expired', 'exchange_rate_corrected', 'exchange_rate_not_approved'])
const STALE_CODES: ReadonlySet<string> = new Set(['precondition_required', 'stale_version', 'precondition_failed'])

/** What a refused request means to the person, whichever status carried it. */
export function failureOf(err: unknown, fallback: string, record: FailureWords): Failure {
  if (err instanceof ConflictError) return { kind: 'stale', message: record.stale }
  if (err instanceof NotFoundError) return { kind: 'closed', message: record.closed }
  if (err instanceof AccessBudgetExceededError) return { kind: 'busy', message: err.message }
  if (err instanceof StepUpRequiredError) return { kind: 'step-up', message: err.message }
  if (err instanceof UserFacingError) {
    if (err.code !== null && STALE_CODES.has(err.code)) return { kind: 'stale', message: record.stale }
    if (err.code !== null && BUSY_CODES.has(err.code)) return { kind: 'busy', message: 'You have made a lot of changes in a short time. Wait a minute, then try again.' }
    const isOvertaken = err.code !== null && OVERTAKEN_CODES.has(err.code)
    if (err.message.trim()) return { kind: isOvertaken ? 'overtaken' : 'rule', message: err.message.trim() }
  }
  return { kind: 'unknown', message: fallback }
}
