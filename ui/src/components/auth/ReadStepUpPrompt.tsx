import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { authApi } from '@/lib/authApi'
import { AccessBudgetExceededError } from '@/lib/errors'
import { registerReadStepUpHandler } from '@/lib/readStepUp'
import { useSignedInUser } from '@/lib/session'
import { StepUpMfaModal } from './StepUpMfaModal'

/** Asks for a fresh check when the server refuses reads for the access budget, then reloads them. */
export function ReadStepUpPrompt() {
  const queryClient = useQueryClient()
  const [reason, setReason] = useState<AccessBudgetExceededError | null>(null)
  const { authenticated } = useSignedInUser()
  // A refusal belongs to the session it came from; signing out or in drops it
  const [session, setSession] = useState(authenticated)
  if (session !== authenticated) {
    setSession(authenticated)
    setReason(null)
  }

  useEffect(() => {
    registerReadStepUpHandler((next) => {
      // The refusal discounts the current window, so the check must not be skipped on its account
      authApi.clearStepUp()
      setReason((open) => open ?? next)
    })
    return () => registerReadStepUpHandler(null)
  }, [])

  return (
    <StepUpMfaModal
      open={reason !== null && authenticated}
      purpose="keep viewing these records"
      notice={reason?.message}
      onClose={() => setReason(null)}
      onVerified={() => {
        setReason(null)
        void queryClient.refetchQueries({ type: 'active', predicate: (q) => q.state.error instanceof AccessBudgetExceededError })
      }}
    />
  )
}
