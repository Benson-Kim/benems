import { AccessBudgetExceededError } from './errors'

type Handler = (reason: AccessBudgetExceededError) => void

let handler: Handler | null = null
let pending: AccessBudgetExceededError | null = null

/**
 * Reads refused for the access budget need a check of their own, because no action gate wraps
 * them. A refusal that arrives before the prompt is mounted is kept until it is.
 */
export function registerReadStepUpHandler(next: Handler | null): void {
  handler = next
  if (next && pending) {
    const reason = pending
    pending = null
    next(reason)
  }
}

export function requestReadStepUp(reason: AccessBudgetExceededError): void {
  if (handler) handler(reason)
  else pending = reason
}
