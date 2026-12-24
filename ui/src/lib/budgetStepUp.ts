import { AccessBudgetExceededError } from './errors'
import { subscribeSession } from './session'
import { registerSessionTeardown } from './sessionTeardown'

type Prompt = (reason: AccessBudgetExceededError) => void

let prompt: Prompt | null = null
let unshown: AccessBudgetExceededError | null = null
let waiting: { promise: Promise<boolean>; settle: (verified: boolean) => void } | null = null

/**
 * Opens the identity check for an access budget refusal. A refusal that arrives before the prompt
 * is mounted (while records load at sign-in) is kept and shown as soon as it is.
 */
export function registerBudgetStepUpPrompt(next: Prompt | null): void {
  prompt = next
  if (next && unshown) {
    const reason = unshown
    unshown = null
    next(reason)
  }
}

/**
 * Resolves true once the person confirms it is them, false if they cancel or the session ends.
 * Every request refused while the check is open waits on the same check, so a burst of refusals
 * asks once.
 */
export function confirmForAccessBudget(reason: AccessBudgetExceededError, signal?: AbortSignal | null): Promise<boolean> {
  if (signal?.aborted) return Promise.reject(signal.reason)
  let shared = waiting?.promise
  if (!shared) {
    let settle!: (verified: boolean) => void
    shared = new Promise<boolean>((resolve) => {
      settle = resolve
    })
    waiting = { promise: shared, settle }
    if (prompt) prompt(reason)
    else unshown = reason
  }
  if (!signal) return shared
  const settled = shared
  return new Promise<boolean>((resolve, reject) => {
    const onAbort = () => reject(signal.reason)
    signal.addEventListener('abort', onAbort, { once: true })
    void settled.then((verified) => {
      signal.removeEventListener('abort', onAbort)
      resolve(verified)
    })
  })
}

export function settleAccessBudgetCheck(verified: boolean): void {
  const current = waiting
  waiting = null
  unshown = null
  current?.settle(verified)
}

registerSessionTeardown('access-budget-check', () => settleAccessBudgetCheck(false))
// A new identity without a sign-out runs no teardown; the check was asked of the previous one
subscribeSession(() => settleAccessBudgetCheck(false))
