import { useCallback, useRef, useState } from 'react'
import { authApi } from '@/lib/authApi'
import { runWithStepUp, type StepUpAction } from '@/lib/stepUpRetry'
import { StepUpMfaModal } from './StepUpMfaModal'

/**
 * Runs a sensitive action only after a recent step-up check (see runWithStepUp). Errors other
 * than step-up are the action's own to report. Render `modal` once in the page.
 */
export function useStepUpGate(purpose: string, onVerified?: () => void) {
  const pending = useRef<StepUpAction | null>(null)
  const [open, setOpen] = useState(false)

  const requireStepUp = useCallback((action: StepUpAction) => {
    void runWithStepUp(action, {
      hasRecentStepUp: () => authApi.hasRecentStepUp(),
      clearStepUp: () => authApi.clearStepUp(),
      ask: (then) => {
        pending.current = then
        setOpen(true)
      },
    }).catch(() => undefined)
  }, [])

  const close = () => {
    pending.current = null
    setOpen(false)
  }

  const modal = (
    <StepUpMfaModal
      open={open}
      purpose={purpose}
      onClose={close}
      onVerified={() => {
        const action = pending.current
        close()
        onVerified?.()
        void Promise.resolve(action?.()).catch(() => undefined)
      }}
    />
  )

  return { requireStepUp, modal }
}
