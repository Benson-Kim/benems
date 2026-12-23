import { AccessBudgetExceededError, StepUpRequiredError } from './errors'

export type StepUpAction = () => void | Promise<void>

export interface StepUpOptions {
  /**
   * False runs the action first and asks only if the server refuses it. For actions the server
   * allows on a fresh session, such as setting up a first authenticator, which a person with no
   * second factor yet could not confirm.
   */
  askFirst?: boolean
}

export interface StepUpControls {
  hasRecentStepUp: () => boolean
  clearStepUp: () => void
  /** Opens the check; `then` runs once the person confirms it is them. `reason` is the server's refusal, if any. */
  ask: (then: StepUpAction, reason?: StepUpRequiredError) => void
}

/**
 * Runs the action now while the step-up window is open, otherwise after the check. A server
 * refusal with step_up_required (its clock says the window closed) opens the check once and
 * retries; a second refusal is final, so the action can never loop. An access budget refusal is
 * final here: the transport has already asked for its check, and it reaches the action only when
 * the person cancelled it or the server refused again after it.
 */
export function runWithStepUp(action: StepUpAction, controls: StepUpControls, options: StepUpOptions = {}): Promise<void> {
  const attempt = async (retried: boolean): Promise<void> => {
    try {
      await action()
    } catch (err) {
      if (!(err instanceof StepUpRequiredError) || err instanceof AccessBudgetExceededError || retried) throw err
      controls.clearStepUp()
      controls.ask(() => attempt(true), err)
    }
  }
  if (options.askFirst === false || controls.hasRecentStepUp()) return attempt(false)
  controls.ask(() => attempt(true))
  return Promise.resolve()
}
