import { useCallback, useRef, useState } from 'react'
import { authApi } from '@/lib/authApi'
import { StepUpRequiredError } from '@/lib/errors'
import { runWithStepUp, type StepUpAction, type StepUpOptions } from '@/lib/stepUpRetry'
import { StepUpMfaModal } from './StepUpMfaModal'

export const STEP_UP_STILL_REFUSED = 'The server still needs you to confirm it is you. Wait a moment, then try again.'

/**
 * Runs a sensitive action only after a recent step-up check (see runWithStepUp). Errors other
 * than step-up are the action's own to report; a refusal that survives the check is shown here,
 * since the action's own handler treats step-up refusals as part of the flow. Render `modal` once.
 */
export function useStepUpGate(purpose: string, onVerified?: () => void) {
  const pending = useRef<StepUpAction | null>(null)
  const [open, setOpen] = useState(false)
  const [stillRefused, setStillRefused] = useState(false)

  const settle = useCallback((work: Promise<void> | void) => {
    void Promise.resolve(work).catch((err: unknown) => {
      if (err instanceof StepUpRequiredError) setStillRefused(true)
    })
  }, [])

  const requireStepUp = useCallback(
    (action: StepUpAction, options?: StepUpOptions) => {
      setStillRefused(false)
      settle(
        runWithStepUp(action, {
          hasRecentStepUp: () => authApi.hasRecentStepUp(),
          clearStepUp: () => authApi.clearStepUp(),
          ask: (then) => {
            pending.current = then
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

  const modal = (
    <>
      {stillRefused && (
        <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
          {STEP_UP_STILL_REFUSED}
        </p>
      )}
      <StepUpMfaModal
        open={open}
        purpose={purpose}
        onClose={close}
        onVerified={() => {
          const action = pending.current
          close()
          onVerified?.()
          settle(action?.())
        }}
      />
    </>
  )

  return { requireStepUp, modal }
}
