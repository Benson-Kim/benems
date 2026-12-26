import { AccessBudgetExceededError, StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'

export type FailureKind = 'stale' | 'closed' | 'step-up' | 'busy' | 'rule' | 'unknown'

export interface Failure {
  readonly kind: FailureKind
  readonly message: string
}

export const STALE_MESSAGE = 'This application changed while you had it open, so nothing was saved. Check the latest details, then try again.'
export const NOT_OPEN_MESSAGE =
  'This application is not open to you. It may have been given to someone else, or you may have a conflict of interest with it.'

/** What to say when a record moved on or is not there. Each page names its own kind of record. */
export interface FailureWords {
  readonly stale: string
  readonly closed: string
}
export const CASE_WORDS: FailureWords = { stale: STALE_MESSAGE, closed: NOT_OPEN_MESSAGE }
export const CYCLE_WORDS: FailureWords = {
  stale: 'This cycle changed while you had it open, so nothing was saved. Check the latest details, then try again.',
  closed: 'This cycle is no longer available.',
}
export const RULES_WORDS: FailureWords = {
  stale: 'These rules changed while you had them open, so nothing was saved. Check the latest ones, then try again.',
  closed: 'These rules are no longer available.',
}
export const CONTEST_WORDS: FailureWords = {
  stale: 'This request changed while you had it open, so nothing was saved. Check the latest details, then try again.',
  closed: 'This request is not open to you.',
}
export const PORTAL_WORDS: FailureWords = { stale: STALE_MESSAGE, closed: 'This application could not be found.' }

const BUSY_CODES: ReadonlySet<string> = new Set(['rate_limited', 'rate_limit_exceeded', 'too_many_requests'])
const STALE_CODES: ReadonlySet<string> = new Set(['precondition_required', 'stale_version', 'precondition_failed'])

/** The record is no longer this person's to read, so nothing of it may stay on screen. */
export const isNoLongerOpen = (err: unknown) => err instanceof NotFoundError || (err instanceof UserFacingError && err.code === 'permission_denied')

/** What a refused request means to the person, whichever status carried it. */
export function failureOf(err: unknown, fallback: string, words: FailureWords = CASE_WORDS): Failure {
  if (err instanceof ConflictError) return { kind: 'stale', message: words.stale }
  if (err instanceof NotFoundError) return { kind: 'closed', message: words.closed }
  if (err instanceof AccessBudgetExceededError) return { kind: 'busy', message: err.message }
  if (err instanceof StepUpRequiredError) return { kind: 'step-up', message: err.message }
  if (err instanceof UserFacingError) {
    if (err.code !== null && STALE_CODES.has(err.code)) return { kind: 'stale', message: words.stale }
    if (err.code !== null && BUSY_CODES.has(err.code)) return { kind: 'busy', message: 'You have made a lot of changes in a short time. Wait a minute, then try again.' }
    if (err.message.trim()) return { kind: 'rule', message: err.message.trim() }
  }
  return { kind: 'unknown', message: fallback }
}
