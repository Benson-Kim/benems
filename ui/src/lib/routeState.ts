export interface HandedNotice {
  tone: 'status' | 'alert'
  text: string
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

/** Safely reads a trimmed non-empty string property from React Router's `unknown` location.state. */
export function readStateString(state: unknown, key: string): string | undefined {
  const obj = asRecord(state)
  if (!obj || !Object.prototype.hasOwnProperty.call(obj, key)) return undefined
  const value = obj[key]
  if (typeof value !== 'string') return undefined
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : undefined
}

/** Safely reads an object with a non-empty string `id` from `location.state`. */
export function readStateRecord<T extends { id: string }>(state: unknown, key: string): T | null {
  const obj = asRecord(state)
  if (!obj || !Object.prototype.hasOwnProperty.call(obj, key)) return null
  const candidate = asRecord(obj[key])
  if (!candidate || !Object.prototype.hasOwnProperty.call(candidate, 'id') || typeof candidate.id !== 'string' || !candidate.id.trim()) return null
  return candidate as unknown as T
}

/** Safely validates a handed `{ notice: { tone, text } }` payload from `location.state`. */
export function readHandedNotice(state: unknown): HandedNotice | null {
  const obj = asRecord(state)
  if (!obj || !Object.prototype.hasOwnProperty.call(obj, 'notice')) return null
  const notice = asRecord(obj.notice)
  if (!notice) return null
  const { tone, text } = notice
  if ((tone !== 'status' && tone !== 'alert') || typeof text !== 'string' || !text.trim()) return null
  return { tone, text }
}

/**
 * Normalizes a raw `location.pathname` the same way React Router matches routes:
 * strips query/hash and trailing slashes, percent-decodes each segment safely
 * (preserving encoded slashes and falling back raw on malformed `%` sequences),
 * and lowercases to match `caseSensitive = false`.
 */
export function normalizeRoutePathname(pathname: string): string {
  // `//exports` must match the same rules as `/exports`, so repeated slashes collapse first
  const bare = pathname.split(/[?#]/)[0].replace(/\/{2,}/g, '/').replace(/\/+$/, '') || '/'
  try {
    return bare
      .split('/')
      .map((seg) => decodeURIComponent(seg).replace(/\//g, '%2F'))
      .join('/')
      .toLowerCase()
  } catch {
    return bare.toLowerCase()
  }
}

/**
 * Validates that a dynamic navigation target is a safe root-relative internal path.
 * Prevents React Router's `validateNavigationTarget(..., "reject")` from throwing
 * synchronously on external URLs, protocol-relative `//` or `/\` paths, or control chars.
 */
const PROBE_ORIGIN = 'https://benems.invalid'

export function toSafeInternalPath(path: unknown): string | null {
  if (typeof path !== 'string') return null
  const trimmed = path.trim()
  if (!trimmed.startsWith('/') || trimmed.startsWith('//') || trimmed.includes('\\')) return null
  for (let i = 0; i < trimmed.length; i += 1) {
    const code = trimmed.charCodeAt(i)
    if (code < 0x20 || code === 0x7f) return null
  }
  // Let the URL parser decide: anything it resolves off this origin is not an internal path
  try {
    const parsed = new URL(trimmed, PROBE_ORIGIN)
    if (parsed.origin !== PROBE_ORIGIN || !parsed.pathname.startsWith('/')) return null
  } catch {
    return null
  }
  return trimmed
}

const POST_LOGIN_EXCLUDED = /^\/(login|invite|mfa\/recovery|account\/password\/(forgotten|reset)|access-denied)(\/|$)/

const locationToPath = (value: unknown): unknown => {
  const loc = asRecord(value)
  if (!loc || typeof loc.pathname !== 'string') return value
  const part = (v: unknown) => (typeof v === 'string' ? v : '')
  return `${loc.pathname}${part(loc.search)}${part(loc.hash)}`
}

/**
 * Where to go after signing in: an internal path, given as a string or a router location, that
 * is not itself a sign-in or error page; otherwise home.
 */
export function toSafePostLoginPath(path: unknown): string {
  const safe = toSafeInternalPath(locationToPath(path))
  if (safe === null) return '/'
  return POST_LOGIN_EXCLUDED.test(normalizeRoutePathname(safe)) ? '/' : safe
}

/** Pages anyone may open without a session. */
export function isPublicAuthPath(pathname: string): boolean {
  const path = normalizeRoutePathname(pathname)
  return (
    path === '/login' ||
    path === '/mfa/recovery' ||
    path === '/invite' ||
    /^\/invite\/[^/]+$/.test(path) ||
    path === '/account/password/forgotten' ||
    path === '/account/password/reset' ||
    /^\/account\/password\/reset\/[^/]+$/.test(path)
  )
}

/**
 * Builds a safe same-origin `To` object from the current React Router location.
 * Collapses repeated leading slashes (e.g. `//events`) so React Router's
 * `validateNavigationTarget` never misparses `createPath(to)` as protocol-relative.
 */
export function currentLocationTarget(location: { pathname: string; search: string; hash: string }) {
  return {
    pathname: location.pathname.replace(/^\/+/, '/') || '/',
    search: location.search,
    hash: location.hash,
  }
}

/** Where a second sign-in step is set up, the one page open to someone who still has to. */
export const SECURITY_SETUP_PATH = '/mfa/setup'
