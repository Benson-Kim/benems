import { useCallback, useRef, useState } from 'react'
import { authApi } from '@/lib/authApi'
import { StepUpMfaModal } from './StepUpMfaModal'

/**
 * Runs a sensitive action only after a recent step-up MFA check: straight away while the last
 * check is fresh, otherwise once the user confirms a code. Render `modal` once in the page.
 */
export function useStepUpGate(purpose: string, onVerified?: () => void) {
  const pending = useRef<(() => void) | null>(null)
  const [open, setOpen] = useState(false)

  const requireStepUp = useCallback((action: () => void) => {
    if (authApi.hasRecentStepUp()) {
      action()
      return
    }
    pending.current = action
    setOpen(true)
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
        action?.()
      }}
    />
  )

  return { requireStepUp, modal }
}
