import { expect, it } from 'vitest'
import { AccessBudgetExceededError, UserFacingError } from '@/lib/errors'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import { failureOf, POOL_WORDS } from './errors'

const of = (err: unknown) => failureOf(err, 'Try again.', POOL_WORDS)

it('tells a moved, a missing and a refused record apart', () => {
  expect(of(new ConflictError(null))).toEqual({ kind: 'stale', message: POOL_WORDS.stale })
  expect(of(new UserFacingError('x', { code: 'precondition_failed' }))).toEqual({ kind: 'stale', message: POOL_WORDS.stale })
  expect(of(new NotFoundError())).toEqual({ kind: 'closed', message: POOL_WORDS.closed })
  expect(of(new UserFacingError('This fund pool does not hold enough.', { code: 'insufficient_funds' }))).toEqual({ kind: 'rule', message: 'This fund pool does not hold enough.' })
  expect(of(new UserFacingError('A newer exchange rate is in use.', { code: 'exchange_rate_replaced' }))).toEqual({ kind: 'overtaken', message: 'A newer exchange rate is in use.' })
  expect(of(new UserFacingError('x', { code: 'rate_limited' })).kind).toBe('busy')
  expect(of(new AccessBudgetExceededError('hour', 100)).kind).toBe('busy')
})

it('shows nothing from inside an unexpected failure', () => {
  expect(of(new TypeError('row 7 is undefined'))).toEqual({ kind: 'unknown', message: 'Try again.' })
})
