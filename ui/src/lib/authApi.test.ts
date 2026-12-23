import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AUTH_PATHS, createAuthApi, InvitationError, MOCK_REJECTED_CODE, mfaCodeProblem, parseIdentity, STEP_UP_WINDOW_MINUTES } from './authApi'
import { StepUpRequiredError, UserFacingError } from './errors'
import { getSignedInUserSnapshot, setViewAs } from './session'

const BASE = 'https://app.test/api/v1'
const ME = { memberId: 'TM-0042', name: 'Amina Wanjiru', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null }

const json = (body: unknown, status = 200) =>
  new Response(status === 204 ? null : JSON.stringify(body), { status, headers: status === 204 ? {} : { 'Content-Type': 'application/json' } })

type Call = { url: string; init: RequestInit }

function stubFetch(...responses: Response[]) {
  const calls: Call[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    calls.push({ url: String(url), init: init ?? {} })
    const next = responses.shift()
    if (!next) throw new Error(`Unexpected request to ${String(url)}`)
    return next
  })
  return calls
}

const header = (call: Call, name: string) => new Headers(call.init.headers).get(name)

describe('authApi in API mode', () => {
  const api = () => createAuthApi({ apiMode: true, baseUrl: BASE })

  beforeEach(() => {
    vi.stubGlobal('document', { cookie: '__Host-kh_csrftoken=csrf-value-1' })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    setViewAs(null)
  })

  it('logs in with same-origin cookies and the CSRF header, then reads the identity from /me', async () => {
    const calls = stubFetch(json({ status: 200 }), json(ME))
    const result = await api().login('amina@kenyahelp.org', 'correct horse battery')
    expect(result).toEqual({ status: 'authenticated', identity: expect.objectContaining({ memberId: 'TM-0042', initials: 'AW' }) })
    expect(calls[0].url).toBe(`${BASE}${AUTH_PATHS.login}`)
    expect(calls[0].init.method).toBe('POST')
    expect(calls[0].init.credentials).toBe('same-origin')
    expect(header(calls[0], 'X-CSRFToken')).toBe('csrf-value-1')
    expect(calls[1].url).toBe(`${BASE}/me`)
    expect(header(calls[1], 'X-CSRFToken')).toBeNull()
    expect(header(calls[1], 'Authorization')).toBeNull()
  })

  it('falls back to the csrftoken cookie when the __Host- cookie is absent', async () => {
    vi.stubGlobal('document', { cookie: 'csrftoken=plain-cookie' })
    const calls = stubFetch(json({}, 204))
    await api().revokeOtherSessions()
    expect(header(calls[0], 'X-CSRFToken')).toBe('plain-cookie')
  })

  it('reports a pending MFA step from a 401 flow response', async () => {
    stubFetch(json({ status: 401, data: { flows: [{ id: 'mfa_authenticate', is_pending: true }] } }, 401))
    await expect(api().login('amina@kenyahelp.org', 'pw')).resolves.toEqual({ status: 'mfa_required' })
  })

  it('says the credentials are wrong on a plain 400 or 401', async () => {
    stubFetch(json({ status: 400, errors: [] }, 400))
    await expect(api().login('amina@kenyahelp.org', 'pw')).rejects.toThrow('The email or password is not right.')
  })

  it('verifies the MFA code and returns the identity', async () => {
    const calls = stubFetch(json({ status: 200 }), json(ME))
    const identity = await api().verifyMfa({ kind: 'totp', code: '123456' })
    expect(identity.role).toBe('Records steward')
    expect(calls[0].url).toBe(`${BASE}${AUTH_PATHS.mfaAuthenticate}`)
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ code: '123456' })
  })

  it('signs out on the server and clears the local session even when the server call fails', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    const calls = stubFetch(json({ detail: 'boom' }, 500))
    await api().signOut()
    expect(calls[0].init.method).toBe('DELETE')
    expect(calls[0].url).toBe(`${BASE}${AUTH_PATHS.session}`)
    expect(getSignedInUserSnapshot()).toMatchObject({ authenticated: false, role: '' })

    setViewAs(null)
    vi.restoreAllMocks()
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('offline'))
    await expect(api().signOut()).rejects.toBeInstanceOf(UserFacingError)
    expect(getSignedInUserSnapshot().authenticated).toBe(false)
  })

  it('maps invitation failures to invalid, expired and consumed', async () => {
    stubFetch(json({ code: 'invitation_expired' }, 410), json({ code: 'invitation_consumed' }, 400), json({ detail: 'Not found' }, 404))
    const client = api()
    await expect(client.acceptInvitation('tok-1', 'a-long-password')).rejects.toMatchObject({ problem: 'expired' })
    await expect(client.acceptInvitation('tok-2', 'a-long-password')).rejects.toMatchObject({ problem: 'consumed' })
    await expect(client.acceptInvitation('tok-3', 'a-long-password')).rejects.toMatchObject({ problem: 'invalid' })
  })

  it('rejects a short password or malformed token without calling the server', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    await expect(api().acceptInvitation('tok', 'short')).rejects.toThrow(/at least 12/)
    await expect(api().acceptInvitation('a/b', 'a-long-password')).rejects.toBeInstanceOf(InvitationError)
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('accepts an invitation and returns the new identity', async () => {
    const calls = stubFetch(json(ME))
    await expect(api().acceptInvitation(' tok-ok ', 'a-long-password')).resolves.toMatchObject({ memberId: 'TM-0042' })
    expect(calls[0].url).toBe(`${BASE}/invitations/accept`)
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ token: 'tok-ok', password: 'a-long-password' })
  })

  it('caps the step-up window at the client limit even if the server grants longer', async () => {
    const now = Date.parse('2026-12-23T10:00:00Z')
    const client = createAuthApi({ apiMode: true, baseUrl: BASE, now: () => now })
    stubFetch(json({ validUntil: '2026-12-23T12:00:00Z' }))
    const until = await client.verifyStepUp({ kind: 'totp', code: '654321' })
    expect(until).toBe(now + STEP_UP_WINDOW_MINUTES * 60_000)
  })

  it('lists sessions and revokes one by id', async () => {
    const calls = stubFetch(
      json([{ id: 'S1', user_agent: 'Firefox', ip: '10.0.0.1', last_seen_at: 'now', is_current: true }, { id: 'S2', device: 'Phone' }]),
      json({}, 204),
    )
    const client = api()
    const rows = await client.listSessions()
    expect(rows.map((r) => [r.id, r.current])).toEqual([
      ['S1', true],
      ['S2', false],
    ])
    await client.revokeSession('S 2')
    expect(calls[1].url).toBe(`${BASE}/sessions/S%202`)
    expect(calls[1].init.method).toBe('DELETE')
  })

  it('sends MFA recovery and access requests to their endpoints', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    const calls = stubFetch(json({ state: 'cooling_off', approvals_received: 2, cooling_off_ends_at: '2026-12-24T10:00:00Z' }), json({ id: 'AR-9' }))
    const client = api()
    await expect(client.requestMfaRecovery('amina@kenyahelp.org', 'Lost my phone, call 0700')).resolves.toMatchObject({
      state: 'cooling_off',
      approvalsReceived: 2,
      coolingOffEndsAt: '2026-12-24T10:00:00Z',
    })
    await expect(client.requestAccess({ kind: 'renewal', reason: 'Term 1 reporting work', path: '/reports', refusal: 'grant-expired' })).resolves.toEqual({
      id: 'AR-9',
      status: 'submitted',
    })
    expect(calls.map((c) => c.url)).toEqual([`${BASE}/mfa-recovery`, `${BASE}/access-requests`])
  })
})

describe('authApi in mock mode', () => {
  const api = () => createAuthApi({ apiMode: false, baseUrl: '' })

  afterEach(() => {
    vi.restoreAllMocks()
    setViewAs(null)
  })

  it('never calls the network', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    const client = api()
    await client.login('amina@kenyahelp.org', 'pw')
    await client.verifyMfa({ kind: 'totp', code: '123456' })
    await client.listSessions()
    await client.signOut()
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('always asks for MFA after a password and rejects the reserved wrong code', async () => {
    const client = api()
    await expect(client.login('amina@kenyahelp.org', 'pw')).resolves.toEqual({ status: 'mfa_required' })
    await expect(client.verifyMfa({ kind: 'totp', code: MOCK_REJECTED_CODE })).rejects.toBeInstanceOf(UserFacingError)
  })

  it('returns the same TOTP secret and recovery codes for the same account', async () => {
    const a = api()
    const b = api()
    expect((await a.getTotpSetup()).secret).toBe((await b.getTotpSetup()).secret)
    const first = await a.generateRecoveryCodes()
    expect(first).toEqual(await b.generateRecoveryCodes())
    expect(new Set(first).size).toBe(10)
    expect(await a.generateRecoveryCodes()).not.toEqual(first)
  })

  it('consumes an invitation token on first use', async () => {
    const client = api()
    await client.acceptInvitation('tok-once', 'a-long-password')
    await expect(client.acceptInvitation('tok-once', 'a-long-password')).rejects.toMatchObject({ problem: 'consumed' })
  })

  it('opens a step-up window that expires', async () => {
    let now = 1_000_000
    const client = createAuthApi({ apiMode: false, baseUrl: '', now: () => now })
    expect(() => client.assertRecentStepUp()).toThrow(StepUpRequiredError)
    await client.verifyStepUp({ kind: 'recovery', code: 'ABCD-EFGH' })
    expect(client.hasRecentStepUp()).toBe(true)
    now += STEP_UP_WINDOW_MINUTES * 60_000
    expect(client.hasRecentStepUp()).toBe(false)
    expect(client.stepUpValidUntil()).toBeNull()
  })

  it('revokes other sessions but never the current one', async () => {
    const client = api()
    await expect(client.revokeSession('SES-CURRENT')).rejects.toBeInstanceOf(UserFacingError)
    await client.revokeSession('SES-PHONE')
    expect((await client.listSessions()).map((s) => s.id)).toEqual(['SES-CURRENT', 'SES-LAPTOP'])
    await client.revokeOtherSessions()
    expect((await client.listSessions()).map((s) => s.id)).toEqual(['SES-CURRENT'])
  })

  it('accepts an access request while signed in and refuses it after sign-out', async () => {
    setViewAs(null)
    const client = api()
    await expect(client.requestAccess({ kind: 'access', reason: 'Needed for audit', path: '/x', refusal: 'role-denied' })).resolves.toMatchObject({
      id: 'AR-0001',
    })
    await client.signOut()
    await expect(client.requestAccess({ kind: 'access', reason: 'Needed for audit', path: '/x', refusal: 'role-denied' })).rejects.toThrow(/Sign in/)
  })
})

describe('authApi validation helpers', () => {
  it('checks TOTP and recovery code shapes', () => {
    expect(mfaCodeProblem({ kind: 'totp', code: '123456' })).toBeNull()
    expect(mfaCodeProblem({ kind: 'totp', code: '12345' })).not.toBeNull()
    expect(mfaCodeProblem({ kind: 'recovery', code: 'ABCD-EFGH' })).toBeNull()
    expect(mfaCodeProblem({ kind: 'recovery', code: 'bad code' })).not.toBeNull()
  })

  it('rejects an identity without a role or scope', () => {
    expect(() => parseIdentity({ memberId: 'TM-1', name: 'A B', scope: [] })).toThrow(UserFacingError)
    expect(parseIdentity({ identity: { member_id: 'TM-1', name: 'A B', role: 'Graduate', scope: [], grant_expires_at: '2027-01-01T00:00:00Z' } })).toMatchObject({
      memberId: 'TM-1',
      grantExpiresAt: '2027-01-01T00:00:00Z',
    })
  })
})
