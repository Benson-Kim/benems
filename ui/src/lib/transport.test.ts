import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApiStore, registerUnauthorizedHandler, type AsyncStore } from './apiClient'
import { apiBaseUrlProblem, resolveApiMode } from './apiMode'
import { AccessBudgetExceededError, UserFacingError } from './errors'
import { newIdempotencyKey } from './idempotency'
import { pageTitleFor } from './nav'
import { shouldRetry } from './queryClient'
import { isPublicAuthPath, normalizeRoutePathname, toSafeInternalPath, toSafePostLoginPath } from './routeState'
import { signInSession, signOutSession } from './session'
import type { StoredRecord } from './storeTypes'

interface Item extends StoredRecord {
  name: string
}

const BASE = 'https://app.test/api/v1'
const TOKEN = 't'.repeat(40)
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const headerOf = (init: RequestInit | undefined, name: string) => new Headers(init?.headers).get(name)
const item: Item = { id: 'IT-1', version: 3, archivedAt: null, name: 'One' }

describe('route paths', () => {
  it('collapses repeated slashes so //exports and //login match their rules', () => {
    expect(normalizeRoutePathname('//exports')).toBe('/exports')
    expect(normalizeRoutePathname('/reports//public//')).toBe('/reports/public')
    expect(isPublicAuthPath('//login')).toBe(true)
    expect(isPublicAuthPath('/invite')).toBe(true)
    expect(isPublicAuthPath('/invite/abc')).toBe(true)
    expect(isPublicAuthPath('/invite/abc/more')).toBe(false)
    expect(isPublicAuthPath('/account/password/forgotten')).toBe(true)
    expect(isPublicAuthPath('/account/password/reset')).toBe(true)
    expect(isPublicAuthPath('/account/password/reset/4-abc')).toBe(true)
    expect(isPublicAuthPath('/account/password/reset/4-abc/x')).toBe(false)
    expect(isPublicAuthPath('/exports')).toBe(false)
  })

  it.each([
    ['//evil.test', null],
    ['/\\evil.test', null],
    ['/a\\b', null],
    ['/ok\u0000', null],
    ['https://evil.test', null],
    ['/reports?x=1', '/reports?x=1'],
  ])('toSafeInternalPath(%j) is %j', (input, expected) => {
    expect(toSafeInternalPath(input)).toBe(expected)
  })

  it('never sends someone back to a sign-in or error page after signing in', () => {
    for (const path of ['/login', '//login', '/invite/tok', '/invite', '/mfa/recovery', '/account/password/forgotten', '/account/password/reset', '/account/password/reset/4-abc', '/access-denied', '/LOGIN']) {
      expect(toSafePostLoginPath(path)).toBe('/')
    }
    expect(toSafePostLoginPath('/exports')).toBe('/exports')
    expect(toSafePostLoginPath(42)).toBe('/')
  })

  it('titles pages after their navigation label', () => {
    expect(pageTitleFor('/exports')).toBe('Exports · KenyaHELP')
    expect(pageTitleFor('/login')).toBe('Sign in · KenyaHELP')
    expect(pageTitleFor('/nowhere')).toBe('KenyaHELP')
  })
})

describe('API mode and address', () => {
  it('resolves the mode from the override, then the base URL', () => {
    expect(resolveApiMode('', '')).toBe('mock')
    expect(resolveApiMode('/api/v1', '')).toBe('api')
    expect(resolveApiMode('http://127.0.0.1:3001', '')).toBe('local')
    expect(resolveApiMode('http://127.0.0.1:3001', 'api')).toBe('api')
  })

  it('accepts only same-origin addresses outside development', () => {
    expect(apiBaseUrlProblem('/api/v1', 'https://app.test')).toBeNull()
    expect(apiBaseUrlProblem('https://app.test/api/v1', 'https://app.test')).toBeNull()
    expect(apiBaseUrlProblem('//evil.test/api', 'https://app.test')).not.toBeNull()
    expect(apiBaseUrlProblem('http://app.test/api/v1', 'http://app.test')).not.toBeNull()
    expect(apiBaseUrlProblem('https://other.test/api/v1', 'https://app.test')).not.toBeNull()
    expect(apiBaseUrlProblem('', 'https://app.test')).not.toBeNull()
  })
})

describe('retries and keys', () => {
  it('retries only failures the transport marked as transient, once', () => {
    expect(shouldRetry(0, new UserFacingError('busy', { retryable: true }))).toBe(true)
    expect(shouldRetry(1, new UserFacingError('busy', { retryable: true }))).toBe(false)
    expect(shouldRetry(0, new UserFacingError('denied'))).toBe(false)
    expect(shouldRetry(0, new AccessBudgetExceededError('hour', 40))).toBe(false)
    expect(shouldRetry(0, new TypeError('bug'))).toBe(false)
    expect(shouldRetry(0, new Error('bug'))).toBe(false)
  })

  it('falls back to getRandomValues when randomUUID is missing', () => {
    vi.stubGlobal('crypto', { getRandomValues: (a: Uint8Array) => a.fill(171) })
    expect(newIdempotencyKey()).toBe('ab'.repeat(16))
    vi.unstubAllGlobals()
  })
})

describe('api-mode transport', () => {
  let store: AsyncStore<Item>
  beforeEach(() => {
    vi.stubGlobal('document', { cookie: `csrftoken=${TOKEN}` })
    store = createApiStore<Item>('items', BASE, { mode: 'api', writableFields: ['name'] })
  })
  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    registerUnauthorizedHandler(() => undefined)
  })

  it('PATCHes only writable fields with a strong If-Match and no actor header', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(json({ ...item, version: 4 }))
    await store.update('IT-1', 3, { name: 'Two', role: 'System Admin', version: 99 } as never)
    const [url, init] = fetchSpy.mock.calls[0]
    expect(String(url)).toBe(`${BASE}/items/IT-1`)
    expect(init?.method).toBe('PATCH')
    expect(headerOf(init, 'If-Match')).toBe('"3"')
    expect(headerOf(init, 'X-Actor-Id')).toBeNull()
    expect(headerOf(init, 'X-CSRFToken')).toBe(TOKEN)
    expect(JSON.parse(String(init?.body))).toEqual({ name: 'Two' })
  })

  it('names the grant in use to the real server, and never to the development mock', async () => {
    const identity = { memberId: 'U-1', name: 'Amina', initials: 'A', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' as const }] }
    const mock = createApiStore<Item>('items', BASE, { mode: 'local', writableFields: ['name'] })
    const sent = vi.spyOn(globalThis, 'fetch').mockImplementation(() => Promise.resolve(json([])))
    signInSession({ ...identity, activeGrantId: 'G-1' })
    await store.list()
    await mock.list()
    signInSession(identity)
    await store.list()
    expect(sent.mock.calls.map(([, init]) => headerOf(init, 'X-Active-Grant-Id'))).toEqual(['G-1', null, null])
    signOutSession()
  })

  it('unwraps a paged results envelope', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(json({ count: 1, next: null, results: [item] }))
    await expect(store.list()).resolves.toEqual([item])
  })

  it('treats 429 as final and 503 as retryable', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(json({ detail: 'slow down' }, 429)).mockResolvedValueOnce(json({}, 503))
    const tooMany = await store.get('IT-1').catch((e: unknown) => e)
    expect(tooMany).toMatchObject({ retryable: false })
    const unavailable = await store.get('IT-1').catch((e: unknown) => e)
    expect(unavailable).toMatchObject({ retryable: true })
  })

  it('calls the unauthorized handler on 401', async () => {
    const handler = vi.fn()
    registerUnauthorizedHandler(handler)
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(json({}, 401))
    await expect(store.get('IT-1')).rejects.toThrow(UserFacingError)
    expect(handler).toHaveBeenCalledOnce()
  })

  it('ignores a malformed CSRF cookie and fails closed when the bootstrap sets none', async () => {
    vi.stubGlobal('document', { cookie: 'csrftoken=short' })
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(json({}))
    const err = await store.update('IT-1', 3, { name: 'x' }).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(UserFacingError)
    expect((err as Error).message).toMatch(/secure session/)
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(fetchSpy.mock.calls[0][1]?.method).toBe('GET')
  })

  it('shares one bootstrap request between concurrent writes on a cold page', async () => {
    const jar = { cookie: '' }
    vi.stubGlobal('document', jar)
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (_url, init) => {
      if ((init?.method ?? 'GET') === 'GET') jar.cookie = `csrftoken=${TOKEN}`
      return json({ ...item, version: 4 })
    })
    await Promise.all([store.update('IT-1', 3, { name: 'a' }), store.update('IT-1', 3, { name: 'b' })])
    const gets = fetchSpy.mock.calls.filter(([, init]) => (init?.method ?? 'GET') === 'GET')
    expect(gets).toHaveLength(1)
  })
})
