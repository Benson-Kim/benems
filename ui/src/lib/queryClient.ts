import { QueryClient } from '@tanstack/react-query'
import { isApiMode } from './apiClient'
import { UserFacingError } from './errors'
import { subscribeSession } from './session'
import { ConflictError } from './storeTypes'

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      networkMode: 'always',
      staleTime: 60_000,
      retry: (failureCount, error) => {
        if (error instanceof DOMException && error.name === 'AbortError') return false
        if (error instanceof ConflictError) return false
        if (error instanceof UserFacingError && !error.retryable) return false
        return failureCount < 1
      },
      refetchOnWindowFocus: false,
    },
    mutations: {
      networkMode: 'always',
    },
  },
})

subscribeSession(() => {
  queryClient.clear()
})

if (!isApiMode && typeof window !== 'undefined') {
  window.addEventListener('storage', (event) => {
    if (event.key === 'benems.mock.viewAs') return
    if (event.key !== null && !event.key.startsWith('benems.')) return
    queueMicrotask(() => {
      void queryClient.invalidateQueries()
    })
  })
}
