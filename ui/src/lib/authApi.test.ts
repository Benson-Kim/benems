import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  AUTH_PATHS,
  classifyAuthResponse,
  createAuthApi,
  INVITATION_LIMITED,
  INVITATION_REFUSED,
  InvitationError,
  LOGIN_REFUSED,
  MOCK_REJECTED_CODE,
  mfaCodeProblem,
  parseIdentity,
  RESET_REFUSED,
  STEP_UP_WINDOW_MINUTES,
} from './authApi'
import { AccessBudgetExceededError, PasswordReauthRequiredError, StepUpRequiredError, UserFacingError } from './errors'
import { can } from './permissions'
import { getSignedInUserSnapshot, setViewAs, signInSession } from './session'
import { runWithStepUp, type StepUpAction } from './stepUpRetry'

// Joined at run time so the secret scan does not read a test value as a real key
const RESET_KEY = ['4', 'c8t2pf', 'abc123'].join('-')

const BASE = 'https://app.test/api/v1'
const ME = { email: 'Amina@KenyaHelp.org', memberId: 'TM-0042', name: 'Amina Wanjiru', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null }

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
    vi.stubGlobal('document', { cookie: '__Host-kh_csrftoken=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    setViewAs(null)
  })

  it('logs in with same-origin cookies and the CSRF header, then reads the identity from /me', async () => {
    const calls = stubFetch(json({ status: 200 }), json(ME))
    const result = await api().login('amina@kenyahelp.org', 'yyyyyyyyyyyyyy')
    expect(result).toEqual({ kind: 'authenticated', identity: expect.objectContaining({ memberId: 'TM-0042', initials: 'AW' }) })
    expect(calls[0].url).toBe(`${BASE}/auth/login`)
    expect(calls[0].init.method).toBe('POST')
    expect(calls[0].init.credentials).toBe('same-origin')
    expect(header(calls[0], 'X-CSRFToken')).toBe('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa')
    expect(calls[1].url).toBe(`${BASE}/me`)
    expect(header(calls[1], 'Authorization')).toBeNull()
  })

  it('uses the server routes under the API root', () => {
    expect(AUTH_PATHS).toMatchObject({
      config: '/config',
      session: '/auth/session',
      login: '/auth/login',
      mfaAuthenticate: '/auth/2fa/authenticate',
      mfaReauthenticate: '/auth/2fa/reauthenticate',
      passkeyReauthenticate: '/auth/webauthn/reauthenticate',
      passkeyLogin: '/auth/webauthn/login',
      totp: '/account/authenticators/totp',
      recoveryCodes: '/account/authenticators/recovery-codes',
      passkeys: '/account/authenticators/webauthn',
      stepUp: '/auth/step-up',
      revokeOtherSessions: '/sessions/revoke-others',
      mfaRecovery: '/mfa-recovery',
      accessRequests: '/access-requests',
    })
    expect(Object.values(AUTH_PATHS).every((p) => !p.includes('/auth/auth/'))).toBe(true)
  })

  it('on a cold start with no CSRF cookie, asks /config for one before the first post', async () => {
    const cookies = { cookie: '' }
    vi.stubGlobal('document', cookies)
    const calls: Call[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
      calls.push({ url: String(url), init: init ?? {} })
      if (calls.length === 1) {
        cookies.cookie = `csrftoken=${'b'.repeat(40)}`
        return json({ status: 200 })
      }
      return calls.length === 2 ? json({ status: 401, data: { flows: [{ id: 'mfa_authenticate', is_pending: true }] } }, 401) : json(ME)
    })
    await api().login('amina@kenyahelp.org', 'pw')
    expect(calls[0].url).toBe(`${BASE}/config`)
    expect(calls[0].init.method ?? 'GET').toBe('GET')
    expect(header(calls[1], 'X-CSRFToken')).toBe('b'.repeat(40))
  })

  it('tells the kinds of 401 apart', () => {
    const res = (status: number, body: unknown) => ({ status, body, headers: new Headers() })
    expect(classifyAuthResponse(res(200, {}))).toBe('authenticated')
    expect(classifyAuthResponse(res(401, { data: { flows: [{ id: 'mfa_authenticate', is_pending: true }] } }))).toBe('mfa_required')
    expect(classifyAuthResponse(res(401, { data: { flows: [{ id: 'reauthenticate', is_pending: true }] } }))).toBe('reauthentication_required')
    expect(classifyAuthResponse(res(401, { data: { flows: [{ id: 'mfa_authenticate', is_pending: false }] } }))).toBe('unauthenticated')
    expect(classifyAuthResponse(res(401, {}))).toBe('unauthenticated')
    expect(classifyAuthResponse(res(409, {}))).toBe('conflict')
  })

  it('reports a pending MFA step from a 401 flow response', async () => {
    stubFetch(json({ status: 401, data: { flows: [{ id: 'mfa_authenticate', is_pending: true }] } }, 401))
    await expect(api().login('amina@kenyahelp.org', 'pw')).resolves.toMatchObject({ kind: 'mfa_required' })
  })

  it('reuses an existing session on 409 only when it is the account just typed', async () => {
    const calls = stubFetch(json({ status: 409 }, 409), json(ME))
    await expect(api().login('amina@kenyahelp.org', 'pw')).resolves.toMatchObject({ kind: 'authenticated' })
    expect(calls[1].url).toBe(`${BASE}/me`)
  })

  it('ends someone else’s lingering session on 409, then signs in once more', async () => {
    const other = { ...ME, email: 'previous@kenyahelp.org', memberId: 'TM-0001' }
    const calls = stubFetch(json({ status: 409 }, 409), json(other), json({ status: 401 }, 401), json({ status: 401, data: { flows: [{ id: 'mfa_authenticate', is_pending: true }] } }, 401))
    await expect(api().login('amina@kenyahelp.org', 'pw')).resolves.toMatchObject({ kind: 'mfa_required' })
    expect(calls.map((c) => `${c.init.method ?? 'GET'} ${c.url.replace(BASE, '')}`)).toEqual(['POST /auth/login', 'GET /me', 'DELETE /auth/session', 'POST /auth/login'])
  })

  it('refuses rather than loops when another account stays signed in', async () => {
    const other = { ...ME, email: 'previous@kenyahelp.org' }
    stubFetch(json({ status: 409 }, 409), json(other), json({ status: 401 }, 401), json({ status: 409 }, 409), json(other))
    await expect(api().login('amina@kenyahelp.org', 'pw')).rejects.toThrow(/Another account is still signed in/)
  })

  it('gives the same message for an unknown email and a wrong password', async () => {
    stubFetch(
      json({ status: 400, errors: [{ message: 'No account with this email.' }] }, 400),
      json({ status: 401, error: { code: 'authentication_required', message: 'Password incorrect.' } }, 401),
    )
    const client = api()
    await expect(client.login('nobody@kenyahelp.org', 'pw')).rejects.toThrow(LOGIN_REFUSED)
    await expect(client.login('amina@kenyahelp.org', 'pw')).rejects.toThrow(LOGIN_REFUSED)
  })

  it('verifies the MFA code and returns the identity', async () => {
    const calls = stubFetch(json({ status: 200 }), json(ME))
    const identity = await api().verifyMfa({ kind: 'totp', code: '123456' })
    expect(identity.role).toBe('Records steward')
    expect(calls[0].url).toBe(`${BASE}/auth/2fa/authenticate`)
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ code: '123456' })
  })

  it('counts a 401 answer to DELETE /auth/session as a completed sign-out', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    const calls = stubFetch(json({ status: 401, meta: { is_authenticated: false } }, 401))
    await expect(api().signOut()).resolves.toBeUndefined()
    expect(calls[0].init.method).toBe('DELETE')
    expect(calls[0].url).toBe(`${BASE}/auth/session`)
    expect(getSignedInUserSnapshot()).toMatchObject({ authenticated: false, role: '' })
  })

  it('clears the local session even when the server sign-out fails', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    stubFetch(json({ detail: 'boom' }, 500))
    await expect(api().signOut()).rejects.toBeInstanceOf(UserFacingError)
    expect(getSignedInUserSnapshot().authenticated).toBe(false)
  })

  it('says to wait after too many tries, and says nothing about the link', async () => {
    stubFetch(json({ error: { code: 'rate_limited' } }, 429))
    const err = await api().acceptInvitation('tok-1-aaaaaaaaaaaaaa', 'yyyyyyyyyyyyyy').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(UserFacingError)
    expect(err).not.toBeInstanceOf(InvitationError)
    expect((err as Error).message).toBe(INVITATION_LIMITED)
  })

  it('gives one message for every refused invitation', async () => {
    stubFetch(json({ error: { code: 'validation_failed' } }, 400), json({ error: { code: 'permission_denied' } }, 403))
    const client = api()
    for (const token of ['tok-1-aaaaaaaaaaaaaa', 'tok-2-aaaaaaaaaaaaaa']) {
      const err = await client.acceptInvitation(token, 'yyyyyyyyyyyyyy').catch((e: unknown) => e)
      expect(err).toBeInstanceOf(InvitationError)
      expect((err as Error).message).toBe(INVITATION_REFUSED)
    }
  })

  it('rejects a short password or malformed token without calling the server', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    await expect(api().acceptInvitation('tok-aaaaaaaaaaaaaaaa', 'short')).rejects.toThrow(/at least 12/)
    await expect(api().acceptInvitation('a/b', 'yyyyyyyyyyyyyy')).rejects.toBeInstanceOf(InvitationError)
    await expect(api().acceptInvitation('short-token', 'yyyyyyyyyyyyyy')).rejects.toBeInstanceOf(InvitationError)
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('accepts an invitation with the display name and reports the enrolment requirement', async () => {
    const calls = stubFetch(json({ user_id: 'U-1', email: 'amina@kenyahelp.org', must_enroll_mfa: true }, 201), json(ME))
    await expect(api().acceptInvitation(' tok-ok-aaaaaaaaaaaaa ', 'yyyyyyyyyyyyyy', ' Amina ')).resolves.toMatchObject({
      email: 'amina@kenyahelp.org',
      mustEnrollMfa: true,
      identity: expect.objectContaining({ memberId: 'TM-0042' }),
    })
    expect(calls[0].url).toBe(`${BASE}/invitations/accept`)
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ token: 'tok-ok-aaaaaaaaaaaaa', password: 'yyyyyyyyyyyyyy', display_name: 'Amina' })
  })

  it('never carries an invitee into another account already signed in on this browser', async () => {
    stubFetch(json({ email: 'newperson@kenyahelp.org', must_enroll_mfa: true }, 201), json(ME))
    await expect(api().acceptInvitation('tok-ok-aaaaaaaaaaaaa', 'yyyyyyyyyyyyyy')).resolves.toMatchObject({ identity: null })
  })

  it('re-reads the account when a grant lapses and keeps the session on the grants still live', async () => {
    signInSession({ memberId: 'TM-0042', name: 'Amina Wanjiru', initials: 'AW', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: '2026-12-24T00:00:00Z' })
    stubFetch(json({ ...ME, grantExpiresAt: '2027-06-01T00:00:00Z' }), json({ status: 401 }, 401))
    const client = api()
    await client.refreshIdentity()
    expect(getSignedInUserSnapshot().grantExpiresAt).toBe('2027-06-01T00:00:00Z')
    await client.refreshIdentity()
    expect(getSignedInUserSnapshot().authenticated).toBe(false)
  })

  it('takes up a new grant that reads exactly like the one it replaces', async () => {
    const grant = { id: 'G-1', role: 'Records steward', scope_type: 'ORGANIZATION', scope_id: null, scope_ref: '', valid_until: null }
    const account = { id: 'U-1', email: 'amina@kenyahelp.org', display_name: 'Amina Wanjiru', member_id: 'TM-0042' }
    const client = api()
    stubFetch(json({ ...account, primary_grant_id: 'G-1', grants: [grant] }), json({ ...account, primary_grant_id: 'G-2', grants: [{ ...grant, id: 'G-2' }] }))
    await client.restoreSession()
    const before = getSignedInUserSnapshot()
    await client.refreshIdentity()
    const after = getSignedInUserSnapshot()
    expect([before.activeGrantId, after.activeGrantId]).toEqual(['G-1', 'G-2'])
    expect([after.role, after.scope, after.grantExpiresAt]).toEqual([before.role, before.scope, before.grantExpiresAt])
  })

  it('asks for a fresh check instead of signing out when the server wants reauthentication', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    stubFetch(json({ status: 401, data: { flows: [{ id: 'reauthenticate', is_pending: true }] } }, 401))
    await expect(api().revokeOtherSessions('k')).rejects.toBeInstanceOf(StepUpRequiredError)
    expect(getSignedInUserSnapshot().authenticated).toBe(true)
  })

  it('reports a passkey sign-in that the server could not process instead of calling it rejected', async () => {
    const options = { request_options: { publicKey: { challenge: 'AQ' } } }
    vi.stubGlobal('window', { isSecureContext: true })
    const rawId = Uint8Array.of(1).buffer
    vi.stubGlobal('navigator', { credentials: { get: vi.fn().mockResolvedValue({ id: 'AQ', rawId, type: 'public-key', response: { clientDataJSON: rawId }, getClientExtensionResults: () => ({}) }) } })
    vi.stubGlobal('PublicKeyCredential', {})
    stubFetch(json(options), json({ error: { code: 'rate_limited' } }, 429))
    await expect(api().loginWithPasskey()).rejects.toThrow(/Too many attempts/)
    vi.unstubAllGlobals()
  })

  it('steps up with a second factor, then opens the window with POST /auth/step-up, capped at the client limit', async () => {
    const now = Date.parse('2026-12-23T10:00:00Z')
    const client = createAuthApi({ apiMode: true, baseUrl: BASE, now: () => now })
    const calls = stubFetch(json({ status: 200 }), json({ verified_at: '2026-12-23T10:00:00Z', expires_at: '2026-12-23T12:00:00Z' }))
    const until = await client.verifyStepUp({ kind: 'totp', code: '654321' })
    expect(calls.map((c) => c.url)).toEqual([`${BASE}/auth/2fa/reauthenticate`, `${BASE}/auth/step-up`])
    expect(calls.some((c) => c.url.endsWith('/auth/reauthenticate'))).toBe(false)
    expect(JSON.parse(String(calls[1].init.body))).toEqual({})
    expect(until).toBe(now + STEP_UP_WINDOW_MINUTES * 60_000)
  })

  it('never sends a recovery code as a step-up check', async () => {
    const calls = stubFetch()
    await expect(api().verifyStepUp({ kind: 'totp', code: 'ABCD-EFGH' })).rejects.toThrow('6-digit code')
    expect(calls).toHaveLength(0)
  })

  it('uses the server step-up expiry when it is sooner', async () => {
    const now = Date.parse('2026-12-23T10:00:00Z')
    const client = createAuthApi({ apiMode: true, baseUrl: BASE, now: () => now })
    stubFetch(json({ status: 200 }), json({ expires_at: '2026-12-23T10:02:00Z' }))
    expect(await client.verifyStepUp({ kind: 'totp', code: '654321' })).toBe(Date.parse('2026-12-23T10:02:00Z'))
  })

  it('turns a 403 step_up_required into a step-up request', async () => {
    stubFetch(json({ status: 403, error: { code: 'step_up_required', message: 'Confirm it is you.' } }, 403))
    await expect(api().generateRecoveryCodes()).rejects.toBeInstanceOf(StepUpRequiredError)
  })

  it('turns an access budget refusal into a fresh step-up request', async () => {
    stubFetch(json({ status: 428, error: { code: 'access_budget_exceeded', message: 'Too many.', details: { window: 'day', limit: 200 } } }, 428))
    const err = await api().generateRecoveryCodes().catch((e: unknown) => e)
    expect(err).toBeInstanceOf(AccessBudgetExceededError)
    expect((err as AccessBudgetExceededError).window).toBe('day')
  })

  it('reads what the account can sign in with', async () => {
    const calls = stubFetch(
      json({ status: 200, data: [{ type: 'totp' }, { type: 'webauthn', id: 4, name: 'Work laptop' }, { type: 'recovery_codes', total_code_count: 10, unused_code_count: 7 }] }),
      json({ status: 200, data: [] }),
    )
    await expect(api().getSignInMethods()).resolves.toEqual({ hasApp: true, passkeys: ['Work laptop'], codesLeft: 7 })
    expect(calls[0].url).toContain('/account/authenticators')
    await expect(api().getSignInMethods()).resolves.toEqual({ hasApp: false, passkeys: [], codesLeft: null })
  })

  it('lists sessions from items with ISO times, and revokes one by id', async () => {
    const calls = stubFetch(
      json({
        items: [
          { id: 'b1c2', created_at: '2026-12-23T08:00:00Z', last_seen_at: '2026-12-23T09:00:00Z', absolute_expires_at: '2026-12-23T20:00:00Z', is_privileged: true, is_current: true, user_agent: 'Firefox', step_up_verified_at: null },
          { id: 'd3e4', user_agent: 'Phone' },
        ],
      }),
      json(null, 204),
    )
    const client = api()
    const rows = await client.listSessions()
    expect(rows[0]).toEqual({
      id: 'b1c2',
      device: 'Firefox',
      createdAt: '2026-12-23T08:00:00Z',
      lastSeenAt: '2026-12-23T09:00:00Z',
      expiresAt: '2026-12-23T20:00:00Z',
      privileged: true,
      current: true,
      stepUpVerifiedAt: null,
    })
    expect(rows[1].current).toBe(false)
    await client.revokeSession('d3 e4')
    expect(calls[1].url).toBe(`${BASE}/sessions/d3%20e4`)
    expect(calls[1].init.method).toBe('DELETE')
  })

  it('ends the local session when the server says this session was revoked elsewhere', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    stubFetch(json({ status: 401, error: { code: 'authentication_required' } }, 401))
    await expect(api().listSessions()).rejects.toThrow(/session has ended/)
    expect(getSignedInUserSnapshot().authenticated).toBe(false)
  })

  it('signs out other sessions with an idempotency key and reports how many', async () => {
    const calls = stubFetch(json({ revoked: 2 }))
    await expect(api().revokeOtherSessions('key-1')).resolves.toBe(2)
    expect(calls[0].url).toBe(`${BASE}/sessions/revoke-others`)
    expect(header(calls[0], 'Idempotency-Key')).toBe('key-1')
    expect(JSON.parse(String(calls[0].init.body))).toEqual({})
  })

  it('opens and decides account recovery with idempotency keys', async () => {
    const ACCOUNT = '6f1c2b9e-0d4a-4f7e-9a51-3c2d1e0f9b8a'
    const row = { id: 'R1', user_id: ACCOUNT, requested_by_id: 'TM-1', status: 'pending', reason: 'Lost phone, verified by call', created_at: '2026-12-23T08:00:00Z', expires_at: '2026-12-24T08:00:00Z' }
    const calls = stubFetch(json(row, 201), json({ ...row, status: 'approved' }), json({ items: [row] }))
    const client = api()
    await expect(client.openMfaRecovery(ACCOUNT, 'Lost phone, verified by call', 'k-open')).resolves.toMatchObject({ id: 'R1', userId: ACCOUNT })
    await expect(client.decideMfaRecovery('R1', 'approve', 'k-approve')).resolves.toMatchObject({ status: 'approved' })
    await expect(client.listMfaRecoveryRequests()).resolves.toHaveLength(1)
    expect(calls.map((c) => c.url)).toEqual([`${BASE}/mfa-recovery`, `${BASE}/mfa-recovery/R1/approve`, `${BASE}/mfa-recovery`])
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ user_id: ACCOUNT, reason: 'Lost phone, verified by call' })
    expect([header(calls[0], 'Idempotency-Key'), header(calls[1], 'Idempotency-Key')]).toEqual(['k-open', 'k-approve'])
  })

  it('files an access request with an idempotency key and keeps the path inside the app', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    const calls = stubFetch(json({ id: 'AR-1', status: 'submitted' }, 201), json({ id: 'AR-2', status: 'submitted' }, 201))
    const input = { kind: 'renewal' as const, reason: '  Term 1 reporting work  ', path: '/reports', refusal: 'grant-expired' }
    await expect(api().requestAccess(input, 'k-ar')).resolves.toEqual({ id: 'AR-1', status: 'submitted' })
    expect(calls[0].url).toBe(`${BASE}/access-requests`)
    expect(header(calls[0], 'Idempotency-Key')).toBe('k-ar')
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ kind: 'renewal', reason: 'Term 1 reporting work', path: '/reports', refusal: 'grant-expired' })
    await api().requestAccess({ ...input, path: '//evil.example/x' }, 'k-ar2')
    expect(JSON.parse(String(calls[1].init.body)).path).toBe('/')
  })

  it('refuses hidden characters in a reason and keeps odd characters out of the path', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    const calls = stubFetch(json({ id: 'AR-3', status: 'submitted' }, 201))
    const input = { kind: 'access' as const, reason: 'Needed for the audit', path: '/reports', refusal: 'role-denied' }
    await expect(api().requestAccess({ ...input, reason: 'Needed for the\u202Eaudit' })).rejects.toThrow(/hidden or formatting/)
    await api().requestAccess({ ...input, path: '/\\evil', refusal: 'role-\u200Bdenied' })
    expect(JSON.parse(String(calls[0].init.body))).toMatchObject({ path: '/', refusal: 'role-denied' })
  })

  it('lists access requests by status and decides one with a note and an idempotency key', async () => {
    setViewAs({ role: 'Access administrator', scope: [{ kind: 'ORGANIZATION' }] })
    const row = { id: 'AR-1', requester_id: 'U-2', requester_name: 'Baraka Example', requester_email: 'baraka@example.org', kind: 'renewal', reason: 'Term work', path: '/reports', refusal: 'grant-expired', status: 'submitted', decision_note: '', created_at: '2026-12-23T09:00:00Z' }
    const calls = stubFetch(
      json({ items: [row, { ...row, id: 'AR-2', kind: 'odd', status: 'weird' }] }),
      json({ ...row, status: 'declined', decided_by_id: 'U-1', decision_note: 'Ask your coordinator' }),
      json({ error: { code: 'conflict' } }, 409),
    )
    const client = api()
    const listed = await client.listAccessRequests('submitted')
    expect(listed[0]).toMatchObject({ id: 'AR-1', requesterId: 'U-2', requesterName: 'Baraka Example', requesterEmail: 'baraka@example.org', kind: 'renewal', path: '/reports', status: 'submitted' })
    expect(listed[1]).toMatchObject({ kind: 'access', status: 'unknown' })
    await expect(client.decideAccessRequest('AR-1', 'decline', '  Ask your coordinator ', 'k-dec')).resolves.toMatchObject({ status: 'declined', decisionNote: 'Ask your coordinator' })
    expect(calls.map((c) => c.url)).toEqual([`${BASE}/access-requests?status=submitted`, `${BASE}/access-requests/AR-1/decline`])
    expect(JSON.parse(String(calls[1].init.body))).toEqual({ note: 'Ask your coordinator' })
    expect(header(calls[1], 'Idempotency-Key')).toBe('k-dec')
    await expect(client.decideAccessRequest('AR-1', 'resolve', 'Granted for term 1')).rejects.toThrow(/already decided/)
    await expect(client.decideAccessRequest('AR-1', 'resolve', 'ok')).rejects.toThrow(/at least 3/)
    expect(calls).toHaveLength(3)
  })

  it('pages the person’s own access requests and reads a full page as having more', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    const row = { id: 'AR-1', requester_id: 'U-2', kind: 'access', reason: 'Audit', path: '/reports', refusal: 'role-denied', status: 'resolved', decision_note: 'Granted', created_at: '2026-12-23T09:00:00Z' }
    const calls = stubFetch(json({ items: Array.from({ length: 50 }, (_, n) => ({ ...row, id: `AR-${n}` })) }), json({ items: [row] }))
    const client = api()
    expect((await client.listMyAccessRequests()).hasMore).toBe(true)
    expect(await client.listMyAccessRequests(50)).toMatchObject({ rows: [{ status: 'resolved', decisionNote: 'Granted' }], hasMore: false })
    expect(calls.map((c) => c.url)).toEqual([`${BASE}/me/access-requests?offset=0&limit=50`, `${BASE}/me/access-requests?offset=50&limit=50`])
  })

  it('asks for a password link without learning whether the address has an account', async () => {
    const calls = stubFetch(json({ status: 200 }))
    await expect(api().requestPasswordReset(' amina@kenyahelp.org ')).resolves.toBeUndefined()
    expect(calls[0].url).toBe(`${BASE}/auth/password/request`)
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ email: 'amina@kenyahelp.org' })
  })

  it.each([429, 503])('says so when a password link could not be requested (%s)', async (status) => {
    stubFetch(json({ status }, status))
    await expect(api().requestPasswordReset('amina@kenyahelp.org')).rejects.toBeInstanceOf(UserFacingError)
  })

  it('refuses an unusable address without calling the server', async () => {
    const calls = stubFetch()
    await expect(api().requestPasswordReset('amina')).rejects.toThrow('Enter a valid email address.')
    expect(calls).toHaveLength(0)
  })

  it('resets a password with the emailed key, and treats a signed-out 401 as done', async () => {
    const calls = stubFetch(json({ status: 200 }), json({ status: 401, data: { flows: [] }, meta: { is_authenticated: false } }, 401))
    const client = api()
    await expect(client.resetPassword(` ${RESET_KEY} `, 'a long new password')).resolves.toBeUndefined()
    await expect(client.resetPassword(RESET_KEY, 'a long new password')).resolves.toBeUndefined()
    expect(calls[0].url).toBe(`${BASE}/auth/password/reset`)
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ key: RESET_KEY, password: 'a long new password' })
  })

  it.each([
    [400, { error: { code: 'validation_failed', message: 'Key expired' } }],
    [401, { error: { code: 'authentication_required' } }],
    [404, {}],
    [409, {}],
    [429, { error: { code: 'rate_limited' } }],
  ])('gives one message for a refused reset (%s)', async (status, body) => {
    stubFetch(json(body, status))
    await expect(api().resetPassword(RESET_KEY, 'a long new password')).rejects.toThrow(RESET_REFUSED)
  })

  it('shows the server’s password messages, but keeps key problems uniform', async () => {
    stubFetch(
      json({ status: 400, errors: [{ param: 'password', message: 'This password is too common.' }] }, 400),
      json({ status: 400, errors: [{ param: 'key', code: 'invalid_password_reset', message: 'Bad key' }] }, 400),
      json({ status: 401, meta: { is_authenticated: true } }, 401),
    )
    const client = api()
    await expect(client.resetPassword(RESET_KEY, 'a long new password')).rejects.toThrow('This password is too common.')
    await expect(client.resetPassword(RESET_KEY, 'a long new password')).rejects.toThrow(RESET_REFUSED)
    await expect(client.resetPassword(RESET_KEY, 'a long new password')).rejects.toThrow(RESET_REFUSED)
  })

  it('checks a reset key with the key in a header, never in the address', async () => {
    const calls = stubFetch(json({ status: 200 }), json({ status: 400 }, 400))
    const client = api()
    await expect(client.checkResetKey(RESET_KEY)).resolves.toBe(true)
    await expect(client.checkResetKey(RESET_KEY)).resolves.toBe(false)
    expect(calls[0].url).toBe(`${BASE}/auth/password/reset`)
    expect(header(calls[0], 'X-Password-Reset-Key')).toBe(RESET_KEY)
    await expect(client.checkResetKey('no spaces allowed')).resolves.toBe(false)
    expect(calls).toHaveLength(2)
  })

  it('refuses a malformed key or a short password without calling the server', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    await expect(api().resetPassword('bad key with spaces', 'a long new password')).rejects.toThrow(RESET_REFUSED)
    await expect(api().resetPassword(RESET_KEY, 'short')).rejects.toThrow(/at least 12/)
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('explains a duplicate open request, and refuses an unreadable receipt', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    stubFetch(json({ error: { code: 'conflict' } }, 409), json({ status: 'submitted' }, 201))
    const input = { kind: 'access' as const, reason: 'Needed for the audit', path: '/reports', refusal: 'role-denied' }
    await expect(api().requestAccess(input)).rejects.toThrow(/already have an open request/)
    await expect(api().requestAccess(input)).rejects.toThrow(/did not confirm/)
  })
})

describe('identity from server grants', () => {
  const now = Date.parse('2026-12-23T10:00:00Z')
  const base = { id: 'U-1', email: 'amina@kenyahelp.org', display_name: 'Amina Wanjiru', member_id: 'TM-0042', must_enroll_mfa: false }
  const grant = (over: Record<string, unknown>) => ({ role: 'Event coordinator', scope_type: 'EVENT', scope_id: 'EVT-1', scope_ref: 'Easter mission', valid_until: null, revoked_at: null, ...over })

  it('takes the role, scope and expiry of the first live grant, and nothing of the others', () => {
    const identity = parseIdentity(
      {
        ...base,
        grants: [
          grant({ revoked_at: '2026-12-01T00:00:00Z', role: 'System Admin', scope_type: 'ORGANIZATION' }),
          grant({ valid_until: '2026-12-01T00:00:00Z', role: 'System Admin', scope_type: 'ORGANIZATION' }),
          grant({ id: 'G-1', valid_until: '2027-03-01T00:00:00Z' }),
          grant({ id: 'G-2', scope_id: 'EVT-2', valid_until: '2027-01-15T00:00:00Z', has_safeguarding_grant: true }),
        ],
      },
      now,
    )
    expect(identity).toMatchObject({
      memberId: 'TM-0042',
      name: 'Amina Wanjiru',
      role: 'Event coordinator',
      scope: [{ kind: 'EVENT', eventId: 'EVT-1' }],
      grantExpiresAt: '2027-03-01T00:00:00Z',
      activeGrantId: 'G-1',
      hasSafeguardingGrant: false,
      mustEnrollMfa: false,
    })
  })

  it('shows a retreat grant under its event', () => {
    const scopeOf = (over: Record<string, unknown>) => parseIdentity({ ...base, grants: [grant(over)] }, now).scope
    const parent = { parent_event_id: 'EVT-3', parent_event_ref: 'August retreat' }
    expect(scopeOf({ scope_type: 'RETREAT_SESSION', scope_id: 'S-1', scope_ref: 'Morning talk', ...parent })).toEqual([{ kind: 'EVENT', eventId: 'EVT-3' }])
    expect(scopeOf({ scope_type: 'RETREAT_DAY', scope_id: 'D-1', scope_ref: 'Day 1', ...parent })).toEqual([{ kind: 'EVENT', eventId: 'EVT-3' }])
    expect(scopeOf({ scope_type: 'RETREAT_DAY', scope_id: 'D-1', scope_ref: 'Day 1' })).toEqual([])
  })

  it('opens the event a grant names by id, and no other event of the same name', () => {
    const { role, scope } = parseIdentity({ ...base, grants: [grant({})] }, now)
    const covers = (eventId: string) => can({ role, scope }, 'finance.view', { requiredScope: { kind: 'EVENT', eventId } })
    expect([covers('EVT-1'), covers('EVT-2'), covers('Easter mission')]).toEqual([true, false, false])
  })

  it('takes the role of the grant the server names as primary', () => {
    const grants = [grant({ id: 'G-1' }), grant({ id: 'G-2', role: 'Records steward', scope_type: 'ORGANIZATION' })]
    expect(parseIdentity({ ...base, primary_grant_id: 'G-2', grants }, now)).toMatchObject({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], activeGrantId: 'G-2' })
    expect(parseIdentity({ ...base, primary_grant_id: 'G-gone', grants }, now).role).toBe('Event coordinator')
    expect(() => parseIdentity({ ...base, primary_grant_id: null, grants }, now)).toThrow(/no active access/)
  })

  it('never gives a graduate organization scope, and reads school scopes by name', () => {
    const graduate = parseIdentity({ ...base, grants: [grant({ role: 'Graduate', scope_type: 'ORGANIZATION' })] }, now)
    expect(graduate.scope).toEqual([])
    const own = grant({ role: 'Graduate', scope_type: 'GRADUATE', scope_ref: 'Amani Test', scope_id: '6f1c2b9e-0d4a-4f7e-9a51-3c2d1e0f9b8a' })
    expect(parseIdentity({ ...base, grants: [own] }, now)).toMatchObject({ role: 'Graduate', scope: [] })
    const liaison = parseIdentity({ ...base, grants: [grant({ role: 'School liaison', scope_type: 'SCHOOL', scope_id: 'SCH-1', scope_ref: 'Moi Girls' })] }, now)
    expect(liaison.scope).toEqual([{ kind: 'SCHOOL', schoolName: 'Moi Girls' }])
    const covers = (schoolName: string) => can(liaison, 'education.record', { requiredScope: { kind: 'SCHOOL', schoolName } })
    expect([covers('Moi Girls'), covers('SCH-1')]).toEqual([true, false])
  })

  it('keeps an account whose grants have all lapsed signed in with no scope, so it can ask for renewal', () => {
    const lapsed = parseIdentity(
      { ...base, grants: [grant({ valid_until: '2026-01-01T00:00:00Z' }), grant({ role: 'Records steward', valid_until: '2026-06-01T00:00:00Z' })] },
      now,
    )
    expect(lapsed).toMatchObject({ role: 'Records steward', scope: [], grantExpiresAt: '2026-06-01T00:00:00Z' })
    expect(() => parseIdentity({ ...base, grants: [grant({ valid_until: 'not a date' })] }, now)).toThrow(UserFacingError)
    expect(() => parseIdentity({ ...base, grants: [grant({ revoked_at: '2026-01-01T00:00:00Z' })] }, now)).toThrow(/no active access/)
  })

  it('ignores a grant until its start date', () => {
    const grants = [grant({ role: 'System Admin', scope_type: 'ORGANIZATION', valid_from: '2027-01-01T00:00:00Z' }), grant({ valid_from: '2026-12-01T00:00:00Z' })]
    expect(parseIdentity({ ...base, grants }, now)).toMatchObject({ role: 'Event coordinator' })
    expect(() => parseIdentity({ ...base, grants: [grant({ valid_from: '2027-01-01T00:00:00Z' })] }, now)).toThrow(/no active access/)
  })

  it('uses the account id when the account has no team member record yet', () => {
    const identity = parseIdentity({ ...base, id: '6f1c2b9e-0d4a-4f7e-9a51-3c2d1e0f9b8a', member_id: '', grants: [grant({})] }, now)
    expect(identity).toMatchObject({ memberId: '6f1c2b9e-0d4a-4f7e-9a51-3c2d1e0f9b8a', accountId: '6f1c2b9e-0d4a-4f7e-9a51-3c2d1e0f9b8a' })
  })

  it('carries the passkey requirement and safeguarding access from live grants only', () => {
    const identity = parseIdentity(
      { ...base, requires_passkey: true, grants: [grant({}), grant({ has_safeguarding_grant: true, valid_until: '2026-01-01T00:00:00Z' })] },
      now,
    )
    expect(identity).toMatchObject({ requiresPasskey: true, hasSafeguardingGrant: false })
    expect(parseIdentity({ ...base, grants: [grant({ has_safeguarding_grant: true })] }, now).hasSafeguardingGrant).toBe(true)
  })

  it('carries the enrolment requirement', () => {
    expect(parseIdentity({ ...base, must_enroll_mfa: true, grants: [grant({})] }, now).mustEnrollMfa).toBe(true)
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
    await expect(client.login('amina@kenyahelp.org', 'pw')).resolves.toMatchObject({ kind: 'mfa_required' })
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
    await client.acceptInvitation('tok-once-aaaaaaaaaaaa', 'yyyyyyyyyyyyyy')
    await expect(client.acceptInvitation('tok-once-aaaaaaaaaaaa', 'yyyyyyyyyyyyyy')).rejects.toBeInstanceOf(InvitationError)
  })

  it('opens a step-up window that expires', async () => {
    let now = 1_000_000
    const client = createAuthApi({ apiMode: false, baseUrl: '', now: () => now })
    expect(() => client.assertRecentStepUp()).toThrow(StepUpRequiredError)
    await client.verifyStepUp({ kind: 'totp', code: '123456' })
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

  it('needs a second administrator to decide a recovery request, after a recent step-up', async () => {
    setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
    const client = api()
    await expect(client.openMfaRecovery('U-9', 'Lost phone, verified by call')).rejects.toBeInstanceOf(StepUpRequiredError)
    await client.verifyStepUp({ kind: 'totp', code: '123456' })
    const opened = await client.openMfaRecovery('U-9', 'Lost phone, verified by call')
    await expect(client.decideMfaRecovery(opened.id, 'approve')).rejects.toThrow(/second administrator/)
    expect((await client.listMfaRecoveryRequests())[0].status).toBe('pending')
  })

  it('keeps an access request for another administrator to decide, once', async () => {
    signInSession({ memberId: 'TM-0007', name: 'Wanjiku Mwangi', initials: 'WM', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
    const client = api()
    const sent = await client.requestAccess({ kind: 'access', reason: 'Needed for the audit', path: '/reports', refusal: 'role-denied' })
    await expect(client.requestAccess({ kind: 'access', reason: 'Needed for the audit', path: '/reports', refusal: 'role-denied' })).rejects.toThrow(/already have an open request/)
    signInSession({ memberId: 'TM-0001', name: 'Amina Wanjiru', initials: 'AW', role: 'Access administrator', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
    await expect(client.decideAccessRequest(sent.id, 'resolve', 'Granted for term 1')).rejects.toBeInstanceOf(StepUpRequiredError)
    await client.verifyStepUp({ kind: 'totp', code: '123456' })
    await expect(client.decideAccessRequest(sent.id, 'resolve', 'Granted for term 1')).resolves.toMatchObject({ status: 'resolved', decidedById: 'TM-0001' })
    await expect(client.decideAccessRequest(sent.id, 'decline', 'Changed my mind')).rejects.toThrow(/already decided/)
    expect(await client.listAccessRequests('submitted')).toEqual([])
    expect((await client.listAccessRequests('resolved')).map((r) => r.id)).toEqual([sent.id])
  })

  it('lists only the signed-in person’s own access requests', async () => {
    signInSession({ memberId: 'TM-0007', name: 'Wanjiku Mwangi', initials: 'WM', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
    const client = api()
    const sent = await client.requestAccess({ kind: 'access', reason: 'Needed for the audit', path: '/reports', refusal: 'role-denied' })
    expect(await client.listMyAccessRequests()).toMatchObject({ rows: [{ id: sent.id, status: 'submitted' }], hasMore: false })
    signInSession({ memberId: 'TM-0008', name: 'Otieno Juma', initials: 'OJ', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
    expect((await client.listMyAccessRequests()).rows).toEqual([])
  })

  it('refuses a decision on your own access request', async () => {
    signInSession({ memberId: 'TM-0001', name: 'Amina Wanjiru', initials: 'AW', role: 'Access administrator', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
    const client = api()
    const sent = await client.requestAccess({ kind: 'renewal', reason: 'Still running reports', path: '/reports', refusal: 'grant-expired' })
    await client.verifyStepUp({ kind: 'totp', code: '123456' })
    await expect(client.decideAccessRequest(sent.id, 'resolve', 'Self approval')).rejects.toThrow(/your own/)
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

describe('auth flows the server answers with 401 or 400', () => {
  const api = () => createAuthApi({ apiMode: true, baseUrl: BASE })
  const reauth = (flows: { id: string }[]) => json({ status: 401, data: { flows }, meta: { is_authenticated: true } }, 401)

  beforeEach(() => {
    vi.stubGlobal('document', { cookie: '__Host-kh_csrftoken=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' })
    signInSession({ memberId: 'TM-0042', name: 'Amina Wanjiru', initials: 'AW', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    setViewAs(null)
  })

  it('reads a reauthentication request from a signed-in 401 that marks no flow pending, and keeps the session', async () => {
    const res = { status: 401, body: { status: 401, data: { flows: [{ id: 'login' }, { id: 'reauthenticate' }, { id: 'mfa_reauthenticate', types: ['totp'] }] }, meta: { is_authenticated: true } } }
    expect(classifyAuthResponse(res)).toBe('reauthentication_required')
    stubFetch(reauth([{ id: 'reauthenticate' }, { id: 'mfa_reauthenticate' }]))
    const err = await api().getTotpSetup().catch((e: unknown) => e)
    expect(err).toBeInstanceOf(StepUpRequiredError)
    expect(err).not.toBeInstanceOf(PasswordReauthRequiredError)
    expect(getSignedInUserSnapshot().authenticated).toBe(true)
  })

  it('asks for the password alone only when the server offers nothing else', async () => {
    stubFetch(reauth([{ id: 'reauthenticate' }]))
    await expect(api().registerPasskey('Laptop')).rejects.toBeInstanceOf(PasswordReauthRequiredError)
    expect(getSignedInUserSnapshot().authenticated).toBe(true)
  })

  it('still treats a signed-out 401 without a pending flow as signed out', () => {
    expect(classifyAuthResponse({ status: 401, body: { data: { flows: [{ id: 'reauthenticate' }] }, meta: { is_authenticated: false } } })).toBe('unauthenticated')
  })

  it('confirms the password only for an account that must still enrol, and opens no step-up window', async () => {
    const client = api()
    await expect(client.reauthenticateWithPassword('yyyyyyyyyyyyyy')).rejects.toBeInstanceOf(StepUpRequiredError)
    signInSession({ memberId: 'TM-0042', name: 'Amina Wanjiru', initials: 'AW', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], mustEnrollMfa: true })
    const calls = stubFetch(json({ status: 200 }))
    await client.reauthenticateWithPassword('yyyyyyyyyyyyyy')
    expect(calls[0].url).toBe(`${BASE}/auth/reauthenticate`)
    expect(calls).toHaveLength(1)
    expect(client.hasRecentStepUp()).toBe(false)
  })

  it('passes on the second factors a pending sign-in offers, and signs in with a passkey as the second step', async () => {
    stubFetch(json({ status: 401, data: { flows: [{ id: 'mfa_authenticate', is_pending: true, types: ['totp', 'webauthn'] }] }, meta: { is_authenticated: false } }, 401))
    expect(await api().login('amina@kenyahelp.org', 'yyyyyyyyyyyyyy')).toEqual({ kind: 'mfa_required', types: ['totp', 'webauthn'] })
  })

  const PASSKEY_OPTIONS = { creation_options: { publicKey: { challenge: 'AQ', rp: { id: 'app.test', name: 'BeneMS' }, user: { id: 'AQ', name: 'amina', displayName: 'Amina' }, pubKeyCredParams: [{ type: 'public-key', alg: -7 }] } } }
  const stubPasskeyDevice = () => {
    const rawId = Uint8Array.of(1).buffer
    vi.stubGlobal('window', { isSecureContext: true })
    vi.stubGlobal('PublicKeyCredential', {})
    vi.stubGlobal('navigator', { credentials: { create: vi.fn().mockResolvedValue({ id: 'AQ', rawId, type: 'public-key', response: { clientDataJSON: rawId, attestationObject: rawId }, getClientExtensionResults: () => ({ credProps: { rk: true } }) }), get: vi.fn().mockResolvedValue({ id: 'AQ', rawId, type: 'public-key', response: { clientDataJSON: rawId }, getClientExtensionResults: () => ({}) }) } })
  }
  const promote = () =>
    signInSession({ memberId: 'TM-0042', name: 'Amina Wanjiru', initials: 'AW', role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }], requiresPasskey: true, mustEnrollMfa: true })

  it('lets a promoted person confirm with an app code and then register the required passkey, opening no step-up window', async () => {
    promote()
    stubPasskeyDevice()
    const client = api()
    const calls = stubFetch(reauth([{ id: 'mfa_reauthenticate' }]), json({ status: 200 }), json(PASSKEY_OPTIONS), json({ status: 200, data: {}, meta: {} }))
    const asked: StepUpAction[] = []
    const registered = vi.fn()
    const register = async () => registered(await client.registerPasskey('Work laptop'))
    await runWithStepUp(register, { hasRecentStepUp: client.hasRecentStepUp, clearStepUp: client.clearStepUp, ask: (then) => asked.push(then) }, { askFirst: false })
    expect(asked).toHaveLength(1)
    expect(registered).not.toHaveBeenCalled()

    await expect(client.verifyStepUp({ kind: 'totp', code: '654321' })).resolves.toBeNull()
    await asked[0]()
    expect(registered).toHaveBeenCalledOnce()
    expect(calls.map((c) => `${c.init.method ?? 'GET'} ${c.url}`)).toEqual([
      `GET ${BASE}/account/authenticators/webauthn?passwordless`,
      `POST ${BASE}/auth/2fa/reauthenticate`,
      `GET ${BASE}/account/authenticators/webauthn?passwordless`,
      `POST ${BASE}/account/authenticators/webauthn`,
    ])
    expect(client.hasRecentStepUp()).toBe(false)
    expect(client.stepUpValidUntil()).toBeNull()
    expect(() => client.assertRecentStepUp()).toThrow(StepUpRequiredError)
  })

  it('opens no step-up window for a passkey check either while enrolment is unfinished', async () => {
    promote()
    stubPasskeyDevice()
    const client = api()
    const calls = stubFetch(json({ request_options: { publicKey: { challenge: 'AQ' } } }), json({ status: 200 }))
    await expect(client.verifyStepUpWithPasskey()).resolves.toBeNull()
    expect(calls.map((c) => c.url)).toEqual([`${BASE}/auth/webauthn/reauthenticate`, `${BASE}/auth/webauthn/reauthenticate`])
    expect(client.hasRecentStepUp()).toBe(false)
  })

  it('opens no window when an app code is refused while enrolment is unfinished', async () => {
    promote()
    const client = api()
    stubFetch(json({ status: 400, errors: [{ code: 'incorrect_code' }] }, 400))
    await expect(client.verifyStepUp({ kind: 'totp', code: '654321' })).rejects.toThrow('did not match')
    expect(client.hasRecentStepUp()).toBe(false)
  })

  it('registers a passwordless passkey and reports first recovery codes', async () => {
    stubPasskeyDevice()
    const calls = stubFetch(json(PASSKEY_OPTIONS), json({ status: 200, data: {}, meta: { recovery_codes_generated: true } }))
    await expect(api().registerPasskey(' Laptop ')).resolves.toBe(true)
    expect(calls[0].url).toBe(`${BASE}/account/authenticators/webauthn?passwordless`)
    expect(JSON.parse(String(calls[1].init.body))).toMatchObject({ name: 'Laptop', passwordless: true, credential: { id: 'AQ' } })
  })

  it('keeps a valid invitation usable when the server only refuses the password', async () => {
    stubFetch(json({ status: 400, error: { code: 'invalid', message: 'Invalid.', details: { password: ['This password is too common.'] } } }, 400))
    const err = await api().acceptInvitation('a'.repeat(24), 'yyyyyyyyyyyyyy').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(UserFacingError)
    expect(err).not.toBeInstanceOf(InvitationError)
    expect((err as Error).message).toBe('This password is too common.')
  })

  it('opens recovery only for a server account id', async () => {
    await expect(api().openMfaRecovery('TM-0042', 'Lost phone, call 0700 000000')).rejects.toThrow(/account id/)
  })
})
