import { StepUpRequiredError, UserFacingError } from './errors'

export const shown = (err: unknown, fallback: string) => (err instanceof UserFacingError ? err.message : fallback)

/** Shows a form's own error and passes only a step-up refusal back to the gate, which asks and retries. */
export const reportUnlessStepUp = (setError: (message: string) => void, fallback: string) => (err: unknown) => {
  if (err instanceof StepUpRequiredError) throw err
  setError(shown(err, fallback))
}
