import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AUTH_PATHS, createAuthApi, isWellFormedInvitationToken, RESTORE_TIMEOUT_MS, STEP_UP_WINDOW_MINUTES } from './authApi'
import { createApiStore, CSRF_BOOTSTRAP_PATH } from './apiClient'
import { UserFacingError } from './errors'
import type { StoredRecord } from './mockStore'
import { getSignedInUserSnapshot, setViewAs, signOutSession } from './session'

const BASE = 'https://app.test/api/v1'
const ME = { memberId: 'TM-0042', name: 'Amina Wanjiru', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null }
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const hang = (_url: RequestInfo | URL, init?: RequestInit) =>
  new Promise<Response>((_resolve, reject) => init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError'))))

const api = () => createAuthApi({ apiMode: true, baseUrl: BASE })

describe('auth client under injected faults', () => {
  beforeEach(() => {
    vi.stubGlobal('document', { cookie: 'csrftoken=cccccccccccccccccccccccccccccccc' })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    setViewAs(null)
  })

  it('hung server on sign-out: this tab is signed out at once, before the server answers', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    vi.spyOn(globalThis, 'fetch').mockImplementation(hang)
    const pending = api().signOut().catch(() => undefined)
    expect(getSignedInUserSnapshot().authenticated).toBe(false)
    vi.restoreAllMocks()
    void pending
  })

  it('dead network on login: a retryable message, and nobody is signed in', async () => {
    signOutSession()
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    const err = await api().login('amina@kenyahelp.org', 'pw').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(UserFacingError)
    expect((err as UserFacingError).retryable).toBe(true)
    expect(getSignedInUserSnapshot().authenticated).toBe(false)
  })

  it('missing CSRF cookie before the first sign-in: asks the server for one, then posts with it', async () => {
    const jar = { cookie: '' }
    vi.stubGlobal('document', jar)
    const calls: string[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
      calls.push(`${init?.method ?? 'GET'} ${String(url)} csrf=${new Headers(init?.headers).get('X-CSRFToken') ?? '-'}`)
      if (calls.length === 1) {
        jar.cookie = 'csrftoken=ffffffffffffffffffffffffffffffff'
        return json({ status: 401 }, 401)
      }
      return calls.length === 2 ? json({ status: 200 }) : json(ME)
    })
    await api().login('amina@kenyahelp.org', 'pw')
    expect(calls[0]).toBe(`GET ${BASE}${CSRF_BOOTSTRAP_PATH} csrf=-`)
    expect(calls[1]).toBe(`POST ${BASE}${AUTH_PATHS.login} csrf=ffffffffffffffffffffffffffffffff`)
  })

  it('proxy error page instead of JSON on /me: restore fails closed, signed out', async () => {
    signOutSession()
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('<html>502 Bad Gateway</html>', { status: 200, headers: { 'Content-Type': 'text/html' } }))
    await expect(api().restoreSession()).resolves.toBe('signed_out')
    expect(getSignedInUserSnapshot().authStatus).toBe('unauthenticated')
  })

  it.each([401, 403])('server answers %i at start-up: nobody is signed in, and the sign-in page may show', async (status) => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json({ status }, status))
    await expect(api().restoreSession()).resolves.toBe('signed_out')
    expect(getSignedInUserSnapshot().authStatus).toBe('unauthenticated')
  })

  it.each([429, 500, 502, 503, 504])('server answers %i at start-up: nothing is known yet, and nobody is signed out', async (status) => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(json({}, status)).mockResolvedValueOnce(json(ME))
    const client = api()
    await expect(client.restoreSession()).resolves.toBe('unreachable')
    expect(getSignedInUserSnapshot()).toMatchObject({ authStatus: 'loading', authenticated: false, memberId: '' })
    await expect(client.restoreSession()).resolves.toBe('signed_in')
    expect(getSignedInUserSnapshot()).toMatchObject({ authenticated: true, memberId: 'TM-0042' })
  })

  it('dead network at start-up: nothing is known yet', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    await expect(api().restoreSession()).resolves.toBe('unreachable')
    expect(getSignedInUserSnapshot().authStatus).toBe('loading')
  })

  it('hung server at start-up: restore gives up after RESTORE_TIMEOUT_MS so the page can say so', async () => {
    signOutSession()
    vi.useFakeTimers()
    vi.spyOn(globalThis, 'fetch').mockImplementation(hang)
    const pending = api().restoreSession()
    await vi.advanceTimersByTimeAsync(RESTORE_TIMEOUT_MS)
    await expect(pending).resolves.toBe('unreachable')
  })

  it('valid server session at start-up: a reload keeps the user signed in', async () => {
    signOutSession()
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(ME))
    await expect(api().restoreSession()).resolves.toBe('signed_in')
    expect(getSignedInUserSnapshot()).toMatchObject({ authenticated: true, memberId: 'TM-0042' })
  })

  it('server clock behind this one: step-up still opens a full window instead of expiring at once', async () => {
    const now = Date.parse('2026-12-23T10:00:00Z')
    const client = createAuthApi({ apiMode: true, baseUrl: BASE, now: () => now })
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json({ validUntil: '2026-12-23T09:58:00Z' }))
    await expect(client.verifyStepUp({ kind: 'totp', code: '123456' })).resolves.toBe(now + STEP_UP_WINDOW_MINUTES * 60_000)
  })

  it('server error on step-up: no window is opened', async () => {
    const client = api()
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json({ detail: 'down' }, 503))
    await expect(client.verifyStepUp({ kind: 'totp', code: '123456' })).rejects.toMatchObject({ retryable: true })
    expect(client.hasRecentStepUp()).toBe(false)
  })

  it('server session expired mid-use: the next record request signs this tab out', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json({ detail: 'Not authenticated' }, 401))
    const store = createApiStore<StoredRecord>('items', BASE)
    await expect(store.list()).rejects.toThrow(/session has expired/)
    expect(getSignedInUserSnapshot().authenticated).toBe(false)
  })
})

describe('isWellFormedInvitationToken', () => {
  it.each([
    ['tok-abc_123-xyz.9~', true],
    ['  tok-abc_123-xyz.9~  ', true],
    ['x'.repeat(16), true],
    ['x'.repeat(128), true],
    ['x'.repeat(15), false],
    ['x'.repeat(129), false],
    ['', false],
    ['a b', false],
    ['a/b', false],
    ['a\u0000b', false],
      ])('%j → %s', (token, ok) => {
    expect(isWellFormedInvitationToken(token)).toBe(ok)
  })
})
