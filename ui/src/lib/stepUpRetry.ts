import { StepUpRequiredError } from './errors'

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
  /** Opens the check; `then` runs once the person confirms it is them. */
  ask: (then: StepUpAction) => void
}

/**
 * Runs the action now while the step-up window is open, otherwise after the check. A server
 * refusal with step_up_required (its clock says the window closed) opens the check once and
 * retries; a second refusal is final, so the action can never loop.
 */
export function runWithStepUp(action: StepUpAction, controls: StepUpControls, options: StepUpOptions = {}): Promise<void> {
  const attempt = async (retried: boolean): Promise<void> => {
    try {
      await action()
    } catch (err) {
      if (!(err instanceof StepUpRequiredError) || retried) throw err
      controls.clearStepUp()
      controls.ask(() => attempt(true))
    }
  }
  if (options.askFirst === false || controls.hasRecentStepUp()) return attempt(false)
  controls.ask(() => attempt(true))
  return Promise.resolve()
}
