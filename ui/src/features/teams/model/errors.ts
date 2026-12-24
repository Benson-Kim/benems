import { AccessBudgetExceededError, StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'

export type FailureKind = 'stale' | 'closed' | 'step-up' | 'busy' | 'rule' | 'unknown'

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

export const MEMBER_WORDS = words('team member')
export const DUTY_WORDS = words('duty')
export const TASK_WORDS = words('task')

const BUSY_CODES: ReadonlySet<string> = new Set(['rate_limited', 'rate_limit_exceeded', 'too_many_requests'])
const STALE_CODES: ReadonlySet<string> = new Set(['precondition_required', 'stale_version', 'precondition_failed'])

/** The record is no longer this person's to read, so nothing of it may stay on screen. */
export const isNoLongerOpen = (err: unknown) => err instanceof NotFoundError || (err instanceof UserFacingError && err.code === 'permission_denied')

/** What a refused request means to the person, whichever status carried it. */
export function failureOf(err: unknown, fallback: string, record: FailureWords): Failure {
  if (err instanceof ConflictError) return { kind: 'stale', message: record.stale }
  if (err instanceof NotFoundError) return { kind: 'closed', message: record.closed }
  if (err instanceof AccessBudgetExceededError) return { kind: 'busy', message: err.message }
  if (err instanceof StepUpRequiredError) return { kind: 'step-up', message: err.message }
  if (err instanceof UserFacingError) {
    if (err.code !== null && STALE_CODES.has(err.code)) return { kind: 'stale', message: record.stale }
    if (err.code !== null && BUSY_CODES.has(err.code)) return { kind: 'busy', message: 'You have made a lot of changes in a short time. Wait a minute, then try again.' }
    if (err.message.trim()) return { kind: 'rule', message: err.message.trim() }
  }
  return { kind: 'unknown', message: fallback }
}
