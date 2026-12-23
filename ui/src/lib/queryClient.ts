import { QueryCache, QueryClient } from '@tanstack/react-query'
import { isApiMode, registerUnauthorizedHandler } from './apiClient'
import { AccessBudgetExceededError, UserFacingError } from './errors'
import { requestReadStepUp } from './readStepUp'
import { resetPortalPreviewSelection } from './portal'
import { getSignedInUserSnapshot, signedInUser, signOutSession, subscribeSession } from './session'
import { registerSessionTeardown, runSessionTeardown } from './sessionTeardown'
import { clearUndoToast } from '@/components/ui/undoToastStore'

/** Only failures the transport marked as transient are retried; bugs, refusals and conflicts never are. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  return error instanceof UserFacingError && error.retryable && failureCount < 1
}

const networkMode = isApiMode ? 'online' : 'always'

export const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (error) => {
      if (error instanceof AccessBudgetExceededError) requestReadStepUp(error)
    },
  }),
  defaultOptions: {
    queries: {
      networkMode,
      staleTime: 60_000,
      retry: shouldRetry,
      refetchOnWindowFocus: false,
    },
    mutations: {
      networkMode,
      retry: false,
    },
  },
})

registerSessionTeardown('undo-toast', clearUndoToast)
registerSessionTeardown('portal-preview', resetPortalPreviewSelection)

/** Drops every query, cached record and per-person object of the previous session. */
export function clearSessionCaches() {
  void queryClient.cancelQueries()
  queryClient.clear()
  runSessionTeardown()
}

let lastEpoch = getSignedInUserSnapshot().sessionEpoch
subscribeSession(() => {
  const { sessionEpoch } = getSignedInUserSnapshot()
  if (sessionEpoch === lastEpoch) return
  lastEpoch = sessionEpoch
  clearSessionCaches()
})

registerUnauthorizedHandler(() => {
  if (signedInUser.authenticated) signOutSession()
})

if (!isApiMode && typeof window !== 'undefined') {
  window.addEventListener('storage', (event) => {
    if (!signedInUser.authenticated) return
    if (event.key === 'benems.mock.viewAs') return
    if (event.key !== null && !event.key.startsWith('benems.')) return
    queueMicrotask(() => {
      if (!signedInUser.authenticated) return
      void queryClient.invalidateQueries()
    })
  })
}
