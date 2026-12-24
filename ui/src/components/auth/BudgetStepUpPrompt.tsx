import { useEffect, useState } from 'react'
import { authApi } from '@/lib/authApi'
import { registerBudgetStepUpPrompt, settleAccessBudgetCheck } from '@/lib/budgetStepUp'
import type { AccessBudgetExceededError } from '@/lib/errors'
import { useSignedInUser } from '@/lib/session'
import { StepUpMfaModal } from './StepUpMfaModal'

/**
 * Asks for a fresh check when the server refuses a request for the access budget. The refused
 * requests wait on it and are sent again once the person confirms. Mounted above the startup
 * loader, because the records loaded at sign-in can be refused too.
 */
export function BudgetStepUpPrompt() {
  const [reason, setReason] = useState<AccessBudgetExceededError | null>(null)
  const { authenticated, sessionEpoch } = useSignedInUser()
  // A refusal belongs to the session it came from; budgetStepUp releases its waiters on the change
  const [session, setSession] = useState(sessionEpoch)
  if (session !== sessionEpoch) {
    setSession(sessionEpoch)
    setReason(null)
  }

  useEffect(() => {
    registerBudgetStepUpPrompt((next) => {
      // The refusal discounts the current window, so the check must not be skipped on its account
      authApi.clearStepUp()
      setReason(next)
    })
    return () => registerBudgetStepUpPrompt(null)
  }, [])

  return (
    <StepUpMfaModal
      open={reason !== null && authenticated}
      purpose="keep going"
      notice={reason?.message}
      onClose={() => {
        setReason(null)
        settleAccessBudgetCheck(false)
      }}
      onVerified={() => {
        setReason(null)
        settleAccessBudgetCheck(true)
      }}
    />
  )
}
