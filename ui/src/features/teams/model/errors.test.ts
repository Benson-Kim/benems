import { describe, expect, it } from 'vitest'
import { AccessBudgetExceededError, StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import { failureOf, isNoLongerOpen, TASK_WORDS } from './errors'

const read = (err: unknown) => failureOf(err, 'Try again.', TASK_WORDS)

describe('a refused request', () => {
  it('is put in words by what it means', () => {
    expect(read(new ConflictError(null))).toEqual({ kind: 'stale', message: TASK_WORDS.stale })
    expect(read(new UserFacingError('x', { code: 'stale_version' })).kind).toBe('stale')
    expect(read(new NotFoundError())).toEqual({ kind: 'closed', message: TASK_WORDS.closed })
    expect(read(new StepUpRequiredError()).kind).toBe('step-up')
    expect(read(new UserFacingError('x', { code: 'rate_limited' })).message).toMatch(/Wait a minute/)
    expect(read(new UserFacingError('This duty has been handed over.', { code: 'duty_handed_over' }))).toEqual({
      kind: 'rule',
      message: 'This duty has been handed over.',
    })
    expect(read(new Error('TypeError: x is undefined'))).toEqual({ kind: 'unknown', message: 'Try again.' })
  })

  it('takes the record off the screen only when it is no longer theirs to read', () => {
    expect(isNoLongerOpen(new NotFoundError())).toBe(true)
    expect(isNoLongerOpen(new UserFacingError('No', { code: 'permission_denied' }))).toBe(true)
    expect(isNoLongerOpen(new AccessBudgetExceededError('hour', 100))).toBe(false)
    expect(isNoLongerOpen(new Error('offline'))).toBe(false)
  })
})
