import { QueryClient } from '@tanstack/react-query'
import { isApiMode, registerUnauthorizedHandler } from './apiClient'
import { UserFacingError } from './errors'
import { resetPortalPreviewSelection } from './portal'
import { getSignedInUserSnapshot, signedInUser, signOutSession, subscribeSession } from './session'
import { clearAppSessionStorage, registerSessionTeardown, runSessionTeardown } from './sessionTeardown'
import { clearUndoToast } from '@/components/ui/undoToastStore'

/** Only failures the transport marked as transient are retried; bugs, refusals and conflicts never are. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  return error instanceof UserFacingError && error.retryable && failureCount < 1
}

const networkMode = isApiMode ? 'online' : 'always'

export const queryClient = new QueryClient({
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
// Set only when a signed-in session ends, so the first load of a signed-out tab keeps the notices it was handed
let sessionJustEnded = false
// A sign-out in another tab only reaches this tab as a session change, so its tab-scoped entries are swept here
registerSessionTeardown('session-storage', () => {
  if (sessionJustEnded) clearAppSessionStorage()
})

/** Drops every query, cached record and per-person object of the previous session. */
export function clearSessionCaches() {
  void queryClient.cancelQueries()
  queryClient.clear()
  runSessionTeardown()
}

let lastEpoch = getSignedInUserSnapshot().sessionEpoch
let wasAuthenticated = getSignedInUserSnapshot().authenticated
subscribeSession(() => {
  const { sessionEpoch, authenticated } = getSignedInUserSnapshot()
  if (sessionEpoch === lastEpoch) return
  lastEpoch = sessionEpoch
  sessionJustEnded = wasAuthenticated && !authenticated
  wasAuthenticated = authenticated
  try {
    clearSessionCaches()
  } finally {
    sessionJustEnded = false
  }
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
