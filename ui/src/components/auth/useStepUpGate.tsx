import { useCallback, useRef, useState } from 'react'
import { authApi } from '@/lib/authApi'
import { AccessBudgetExceededError, PasswordReauthRequiredError, StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { signedInUser } from '@/lib/session'
import { runWithStepUp, type StepUpAction, type StepUpOptions } from '@/lib/stepUpRetry'
import { StepUpMfaModal } from './StepUpMfaModal'

export const STEP_UP_STILL_REFUSED = 'The server still needs you to confirm it is you. Wait a moment, then try again.'

/**
 * Runs a sensitive action only after a recent step-up check (see runWithStepUp). An action may
 * report its own errors; any error it lets escape is shown here so a refused click is never
 * silent, and so is a step-up refusal that survives the check. Render `modal` once, or `prompt`
 * instead when the caller shows `failure` itself, for example inside a dialog that covers the page.
 */
export function useStepUpGate(purpose: string, onVerified?: () => void) {
  const pending = useRef<StepUpAction | null>(null)
  const [open, setOpen] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  const [passwordOnly, setPasswordOnly] = useState(false)

  const settle = useCallback((work: Promise<void> | void) => {
    void Promise.resolve(work).catch((err: unknown) => {
      if (err instanceof AccessBudgetExceededError) setFailure(err.message)
      else if (err instanceof StepUpRequiredError) setFailure(STEP_UP_STILL_REFUSED)
      else setFailure(err instanceof UserFacingError ? err.message : 'This could not be completed. Try again.')
    })
  }, [])

  const requireStepUp = useCallback(
    (action: StepUpAction, options?: StepUpOptions) => {
      setFailure(null)
      settle(
        runWithStepUp(action, {
          hasRecentStepUp: () => authApi.hasRecentStepUp(),
          clearStepUp: () => authApi.clearStepUp(),
          ask: (then, reason) => {
            pending.current = then
            setPasswordOnly(reason instanceof PasswordReauthRequiredError && signedInUser.mustEnrollMfa)
            setOpen(true)
          },
        }, options),
      )
    },
    [settle],
  )

  const close = () => {
    pending.current = null
    setOpen(false)
  }

  const clearFailure = useCallback(() => setFailure(null), [])

  const prompt = (
    <StepUpMfaModal
      open={open}
      purpose={purpose}
      passwordOnly={passwordOnly}
      onClose={close}
      onVerified={() => {
        const action = pending.current
        close()
        onVerified?.()
        settle(action?.())
      }}
    />
  )

  const modal = (
    <>
      {failure && (
        <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
          {failure}
        </p>
      )}
      {prompt}
    </>
  )

  return { requireStepUp, modal, prompt, failure, clearFailure }
}
