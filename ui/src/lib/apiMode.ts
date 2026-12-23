/**
 * mock: seeded records in this browser only. json-server: local development fake server.
 * api: the real server, which owns ids, versions, sessions and every authorization decision.
 */
export type ApiMode = 'mock' | 'json-server' | 'api'

const env = import.meta.env as Record<string, string | boolean | undefined>
const text = (value: string | boolean | undefined): string => (typeof value === 'string' ? value.trim() : '')

const rawBaseUrl = text(env.VITE_API_BASE_URL)

export const apiBaseUrl = rawBaseUrl.replace(/\/+$/, '')

export function resolveApiMode(baseUrl: string, override: string): ApiMode {
  if (override === 'mock' || override === 'json-server' || override === 'api') return override
  if (!baseUrl) return 'mock'
  if (baseUrl.startsWith('/api/') || baseUrl === '/api' || baseUrl.includes('/api/v1')) return 'api'
  return 'json-server'
}

export const apiMode: ApiMode = resolveApiMode(apiBaseUrl, text(env.VITE_API_MODE))

/** True whenever records come from a server (json-server or the real API) rather than this browser. */
export const isApiMode = apiMode !== 'mock'

/** True only against the real server. */
export const isServerApiMode = apiMode === 'api'

/**
 * Outside development the API must be same-origin: a root-relative path, or this page's own
 * origin over HTTPS. Anything else would send session cookies, or ask for them, cross-site.
 */
export function apiBaseUrlProblem(baseUrl: string, pageOrigin: string | null): string | null {
  if (!baseUrl) return 'The API address is not configured.'
  if (baseUrl.startsWith('/') && !baseUrl.startsWith('//') && !baseUrl.startsWith('/\\')) return null
  try {
    const parsed = new URL(baseUrl)
    if (parsed.protocol === 'https:' && pageOrigin !== null && parsed.origin === pageOrigin) return null
  } catch {
    return 'The API address is not a valid URL.'
  }
  return 'The API address must be on this site and use HTTPS.'
}

if (!import.meta.env.DEV && isApiMode) {
  const problem = apiBaseUrlProblem(apiBaseUrl, typeof window === 'undefined' ? null : window.location.origin)
  if (problem) throw new Error(problem)
}
