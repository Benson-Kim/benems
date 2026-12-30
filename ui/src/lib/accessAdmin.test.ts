import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createAccessAdminApi,
  endOfOrgDay,
  grantProblem,
  grantState,
  invitationProblem,
  invitationState,
  isInvitedAlready,
  toInvitation,
  listAllScopes,
  MAX_PICKER_PAGES,
  scopeLabel,
  toGrant,
  type GrantInput,
  type Invitation,
  type InvitationInput,
} from './accessAdmin'
import { StepUpRequiredError, UserFacingError } from './errors'
import { setViewAs, signInSession } from './session'

const BASE = 'https://app.test/api/v1'
const PERSON = '3f2b8c1e-6a4d-4e2b-9c1f-0a1b2c3d4e5f'
const EVENT = '11111111-2222-4333-8444-555555555555'
const RETREAT = '66666666-7777-4888-9999-aaaaaaaaaaaa'

type Call = { url: string; init: RequestInit }
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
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
const bodyOf = (call: Call) => JSON.parse(String(call.init.body)) as Record<string, unknown>
const header = (call: Call, name: string) => new Headers(call.init.headers).get(name)

const grantRow = (over: Record<string, unknown> = {}) => ({
  id: 'g-1',
  user_id: PERSON,
  user_name: 'Baraka Example',
  user_email: 'baraka@example.org',
  role: 'Retreat coordinator',
  scope_type: 'RETREAT_DAY',
  scope_id: RETREAT,
  scope_ref: 'Day 1',
  include_descendants: false,
  parent_event_id: EVENT,
  parent_event_ref: 'Easter Retreat 2027',
  sensitivity_tier: 'standard',
  has_safeguarding_grant: false,
  valid_from: '2026-12-01T00:00:00Z',
  valid_until: null,
  approved_by_id: null,
  revoked_at: null,
  created_at: '2026-12-01T00:00:00Z',
  ...over,
})

const rawInvitation = (over: Record<string, unknown> = {}) => ({ id: 'i-1', email: 'new.person@example.org', intended_role: 'School liaison', scope_type: 'SCHOOL', scope_id: EVENT, scope_ref: 'Moi Girls', include_descendants: false, parent_event_id: null, parent_event_ref: '', sensitivity_tier: 'standard', invited_by_id: null, created_at: '', expires_at: '2026-12-25T00:00:00Z', consumed_at: null, revoked_at: null, ...over })

const grantInput = (over: Partial<GrantInput> = {}): GrantInput => ({
  userId: PERSON,
  role: 'Retreat coordinator',
  scope: { kind: 'RETREAT_DAY', scopeId: RETREAT, includeDescendants: false },
  sensitivityTier: 'standard',
  hasSafeguardingGrant: false,
  validUntilDate: '',
  reason: 'Runs day one of the retreat',
  ...over,
})

const inviteInput = (over: Partial<InvitationInput> = {}): InvitationInput => ({
  email: 'new.person@example.org',
  role: 'School liaison',
  scope: { kind: 'SCHOOL', scopeId: EVENT, includeDescendants: false },
  sensitivityTier: 'standard',
  expiresInHours: 48,
  reason: 'New liaison for the school',
  ...over,
})

beforeEach(() => {
  vi.stubGlobal('document', { cookie: '__Host-kh_csrftoken=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' })
  setViewAs({ role: 'Access administrator', scope: [{ kind: 'ORGANIZATION' }] })
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  setViewAs(null)
})

describe('grant and invitation rules', () => {
  const now = new Date('2026-12-23T09:00:00Z')

  it('needs a registered scope for every kind but the organization, and never sends a scope with the organization', () => {
    expect(grantProblem(grantInput({ scope: { kind: 'RETREAT_DAY', scopeId: null, includeDescendants: false } }), now)).toMatch(/Choose the retreat day/)
    expect(grantProblem(grantInput({ role: 'Records steward', scope: { kind: 'ORGANIZATION', scopeId: null, includeDescendants: false } }), now)).toBeNull()
  })

  it('keeps graduates and school representatives off the whole organization', () => {
    expect(grantProblem(grantInput({ role: 'School representative', scope: { kind: 'ORGANIZATION', scopeId: null, includeDescendants: false } }), now)).toBe(
      'A School representative acts for one school or event, never the whole organization.',
    )
    expect(grantProblem(grantInput({ role: 'Graduate', scope: { kind: 'ORGANIZATION', scopeId: null, includeDescendants: false } }), now)).toBe(
      'A Graduate acts for one graduate, never the whole organization.',
    )
  })

  it('refuses a privileged role unless a system admin is assigning it', () => {
    expect(grantProblem(grantInput({ role: 'Technical operator' }), now)).toMatch(/Only a system admin/)
    setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
    expect(grantProblem(grantInput({ role: 'Technical operator' }), now)).toBeNull()
  })

  it('needs a full account id, an end date still ahead, and a clean reason', () => {
    expect(grantProblem(grantInput({ userId: '' }), now)).toBe('Say who receives the role.')
    expect(grantProblem(grantInput({ userId: 'TM-0042' }), now)).toBe('Enter the whole account id of the person.')
    expect(grantProblem(grantInput({ validUntilDate: '2026-12-22' }), now)).toMatch(/has not passed/)
    expect(grantProblem(grantInput({ validUntilDate: '2026-12-23' }), now)).toBeNull()
    expect(grantProblem(grantInput({ reason: 'ok' }), now)).toMatch(/at least 3/)
    expect(grantProblem(grantInput({ reason: 'Runs\u200Bday one' }), now)).toMatch(/hidden or formatting/)
  })

  it('checks an invitation address and how long the link lasts', () => {
    expect(invitationProblem(inviteInput({ email: 'not an address' }))).toMatch(/valid email/)
    expect(invitationProblem(inviteInput({ expiresInHours: 337 }))).toMatch(/1 to 336 hours/)
    expect(invitationProblem(inviteInput())).toBeNull()
  })

  it('ends a grant at the close of the chosen day in Nairobi', () => {
    expect(new Date(endOfOrgDay('2027-01-31')).toISOString()).toBe('2027-01-31T20:59:59.000Z')
  })

  it('names a retreat scope with its event, and tells live, scheduled, expired and revoked grants apart', () => {
    const grant = toGrant(grantRow())
    expect(scopeLabel(grant)).toBe('Retreat day: Day 1 (Easter Retreat 2027)')
    expect(grantState(grant, now)).toBe('live')
    expect(grantState({ ...grant, validFrom: '2027-01-01T00:00:00Z' }, now)).toBe('scheduled')
    expect(grantState({ ...grant, validUntil: '2026-12-01T00:00:00Z' }, now)).toBe('expired')
    expect(grantState({ ...grant, revokedAt: '2026-12-02T00:00:00Z' }, now)).toBe('revoked')
    expect(invitationState({ revokedAt: null, consumedAt: null, expiresAt: '2026-12-22T00:00:00Z' }, now)).toBe('expired')
  })

  it('refuses a scope kind the app does not know instead of guessing', () => {
    expect(() => toGrant(grantRow({ scope_type: 'REGION' }))).toThrow(UserFacingError)
  })
})

describe('access administration against the server', () => {
  const api = () => createAccessAdminApi({ apiMode: true, baseUrl: BASE })

  it('sends a retreat grant with its registered scope and no parent event fields', async () => {
    const calls = stubFetch(json(grantRow(), 201))
    const created = await api().createGrant(grantInput({ validUntilDate: '2027-01-31' }), 'k-grant')
    expect(calls[0].url).toBe(`${BASE}/grants`)
    expect(header(calls[0], 'Idempotency-Key')).toBe('k-grant')
    const body = bodyOf(calls[0])
    expect(body).toMatchObject({ user_id: PERSON, scope_type: 'RETREAT_DAY', scope_id: RETREAT, scope_ref: '', include_descendants: false, valid_until: '2027-01-31T23:59:59+03:00' })
    expect(Object.keys(body).some((k) => k.startsWith('parent_event'))).toBe(false)
    expect(created.parentEventRef).toBe('Easter Retreat 2027')
  })

  it('sends no scope id for an organization grant, and child activities only for an event', async () => {
    const calls = stubFetch(json(grantRow({ scope_type: 'ORGANIZATION', scope_id: null }), 201), json(grantRow({ scope_type: 'EVENT', scope_id: EVENT }), 201))
    await api().createGrant(grantInput({ role: 'Records steward', scope: { kind: 'ORGANIZATION', scopeId: 'ignored', includeDescendants: true } }))
    expect(bodyOf(calls[0])).toMatchObject({ scope_type: 'ORGANIZATION', scope_id: null, include_descendants: false })
    await api().createGrant(grantInput({ role: 'Event coordinator', scope: { kind: 'EVENT', scopeId: EVENT, includeDescendants: true } }))
    expect(bodyOf(calls[1])).toMatchObject({ scope_type: 'EVENT', scope_id: EVENT, include_descendants: true })
  })

  it('sends safeguarding clearance only when it was ticked, whatever the records level', async () => {
    const calls = stubFetch(json(grantRow(), 201))
    await api().createGrant(grantInput({ sensitivityTier: 'safeguarding' }))
    expect(bodyOf(calls[0])).toMatchObject({ sensitivity_tier: 'safeguarding', has_safeguarding_grant: false })
  })

  it('turns a missing step-up into the step-up error, so the gate can ask for it', async () => {
    stubFetch(json({ error: { code: 'step_up_required', message: 'Confirm it is you.' } }, 403))
    await expect(api().createGrant(grantInput())).rejects.toBeInstanceOf(StepUpRequiredError)
  })

  it('reads the scope list with its filters and pages by offset', async () => {
    const rows = Array.from({ length: 50 }, (_, i) => ({ id: `s-${i}`, kind: 'RETREAT_DAY', name: `Day ${i}`, parent_id: EVENT, parent_name: 'Easter', created_at: '' }))
    const calls = stubFetch(json({ items: rows }))
    const page = await api().listScopes({ kind: 'RETREAT_DAY', parentId: EVENT, offset: 50 })
    expect(calls[0].url).toBe(`${BASE}/scopes?kind=RETREAT_DAY&parent_id=${EVENT}&offset=50&limit=50`)
    expect(page.hasMore).toBe(true)
    expect(page.rows[0]).toMatchObject({ kind: 'RETREAT_DAY', parentId: EVENT, parentName: 'Easter' })
  })

  it('registers a retreat under its event and reports a duplicate name plainly', async () => {
    const calls = stubFetch(json({ id: RETREAT, kind: 'RETREAT_DAY', name: 'Day 1', parent_id: EVENT, parent_name: 'Easter', created_at: '' }, 201), json({ error: { code: 'conflict' } }, 409))
    await api().registerScope('RETREAT_DAY', '  Day   1 ', EVENT, 'k-scope')
    expect(bodyOf(calls[0])).toEqual({ kind: 'RETREAT_DAY', name: 'Day 1', parent_id: EVENT })
    await expect(api().registerScope('RETREAT_DAY', 'Day 1', EVENT)).rejects.toThrow('There is already a retreat day with that name.')
    await expect(api().registerScope('RETREAT_SESSION', 'Morning', null)).rejects.toThrow('Choose the event this retreat belongs to.')
    await expect(api().registerScope('GRADUATE', ' ', null)).rejects.toThrow('Enter their beneficiary code')
    expect(calls).toHaveLength(2)
  })

  it('sends an event or school with no parent, whatever the form held', async () => {
    const calls = stubFetch(json({ id: EVENT, kind: 'SCHOOL', name: 'Moi Girls', parent_id: null, parent_name: '', created_at: '' }, 201))
    await api().registerScope('SCHOOL', 'Moi Girls', RETREAT)
    expect(bodyOf(calls[0]).parent_id).toBeNull()
  })

  it('invites by email and never expects the link back', async () => {
    const calls = stubFetch(
      json(rawInvitation(), 201),
    )
    const created = await api().createInvitation(inviteInput())
    expect(bodyOf(calls[0])).toMatchObject({ email: 'new.person@example.org', intended_role: 'School liaison', scope_type: 'SCHOOL', scope_id: EVENT, expires_in_hours: 48 })
    expect(created).not.toHaveProperty('token')
  })

  it.each([
    ['waiting', 'waiting'],
    ['not_sent', 'not_sent'],
    ['toString', null],
    [undefined, null],
  ])('reads the state of the email %s as %s', (sent, expected) => {
    expect(toInvitation(rawInvitation({ email_state: sent })).emailState).toBe(expected)
  })

  it('reads a revoke that lost a race as already changed', async () => {
    stubFetch(json({ error: { code: 'conflict' } }, 409))
    await expect(api().revokeGrant('g-1', 'Left the programme')).rejects.toThrow(/already changed/)
  })

  it('refuses a person without access administration before calling the server', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    const calls = stubFetch()
    await expect(api().listGrants()).rejects.toBeInstanceOf(UserFacingError)
    await expect(api().createInvitation(inviteInput())).rejects.toBeInstanceOf(UserFacingError)
    expect(calls).toHaveLength(0)
  })

  it('finds accounts by three letters or more, and asks the server only when a search is worth making', async () => {
    const calls = stubFetch(json({ items: [{ id: PERSON, name: 'Baraka Example', email: 'baraka@example.org', is_open: false }] }), json({ error: { code: 'rate_limited' } }, 429))
    for (const text of [' b a ', '123', 'ba1']) await expect(api().findAccounts(text)).rejects.toThrow(/at least 3 letters/)
    expect(calls).toHaveLength(0)
    await expect(api().findAccounts('  Baraka   Ex ')).resolves.toEqual([{ id: PERSON, name: 'Baraka Example', email: 'baraka@example.org', isOpen: false }])
    expect(calls[0].url).toBe(`${BASE}/accounts?search=Baraka+Ex`)
    await expect(api().findAccounts('Baraka')).rejects.toThrow(/Try again later/)
    setViewAs({ role: 'Leadership coordinator', scope: [{ kind: 'ORGANIZATION' }] })
    await expect(api().findAccounts('Baraka')).rejects.toBeInstanceOf(UserFacingError)
    expect(calls).toHaveLength(2)
  })

  it('lets a technical operator read grants but not change them', async () => {
    setViewAs({ role: 'Technical operator', scope: [{ kind: 'ORGANIZATION' }] })
    stubFetch(json({ items: [grantRow({ user_email: null })] }))
    await expect(api().listGrants()).resolves.toMatchObject({ rows: [{ id: 'g-1', userName: 'Baraka Example', userEmail: null }], hasMore: false })
    await expect(api().revokeGrant('g-1', 'Left the programme')).rejects.toThrow(/Only access administrators/)
  })
})

describe('access administration in the demo', () => {
  it('asks for a step-up, then registers, grants and revokes against its own registry', async () => {
    let steppedUp = false
    const api = createAccessAdminApi({ apiMode: false, baseUrl: '', hasRecentStepUp: () => steppedUp })
    signInSession({ memberId: 'TM-0001', name: 'Admin', initials: 'AD', role: 'Access administrator', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
    await expect(api.registerScope('EVENT', 'Easter Retreat', null)).rejects.toBeInstanceOf(StepUpRequiredError)
    steppedUp = true
    const event = await api.registerScope('EVENT', 'Easter Retreat', null)
    const day = await api.registerScope('RETREAT_DAY', 'Day 1', event.id)
    await expect(api.registerScope('EVENT', 'easter  retreat', null)).rejects.toThrow(/already an event/)
    const grant = await api.createGrant(grantInput({ scope: { kind: 'RETREAT_DAY', scopeId: day.id, includeDescendants: false } }))
    expect(grant).toMatchObject({ scopeRef: 'Day 1', parentEventId: event.id, parentEventRef: 'Easter Retreat' })
    await api.revokeGrant(grant.id, 'Retreat cancelled')
    await expect(api.revokeGrant(grant.id, 'Retreat cancelled')).rejects.toThrow(/already changed/)
    expect((await api.listScopes({ kind: 'RETREAT_DAY', parentId: event.id })).rows.map((s) => s.name)).toEqual(['Day 1'])
  })
})

describe('scope pickers', () => {
  it('reads every page, and stops at the cap with a warning flag', async () => {
    const full = (n: number) => ({ rows: Array.from({ length: n }, (_, i) => ({ id: `s${i}`, kind: 'EVENT' as const, name: `E${i}`, parentId: null, parentName: '', createdAt: '' })), hasMore: n === 50 })
    const short = { listScopes: vi.fn().mockResolvedValueOnce(full(50)).mockResolvedValueOnce(full(3)) }
    await expect(listAllScopes(short, { kind: 'EVENT' })).resolves.toMatchObject({ truncated: false })
    expect(short.listScopes).toHaveBeenLastCalledWith({ kind: 'EVENT', offset: 50 })
    const endless = { listScopes: vi.fn().mockResolvedValue(full(50)) }
    const result = await listAllScopes(endless, { kind: 'EVENT' })
    expect(result.truncated).toBe(true)
    expect(endless.listScopes).toHaveBeenCalledTimes(MAX_PICKER_PAGES)
  })
})

describe('a second invitation', () => {
  const now = new Date('2026-05-04T09:00:00Z')
  const open = { email: 'Amani@Example.org', intendedRole: 'Graduate', revokedAt: null, consumedAt: null, expiresAt: '2026-05-05T09:00:00Z' } as Invitation
  const draft = { email: ' amani@example.org ', role: 'Graduate' }

  it('is noticed while the first link still works', () => {
    expect(isInvitedAlready([open], draft, now)).toBe(true)
  })

  it.each([
    ['another role', { intendedRole: 'Content editor' }],
    ['another address', { email: 'juma@example.org' }],
    ['a revoked link', { revokedAt: '2026-05-03T09:00:00Z' }],
    ['a used link', { consumedAt: '2026-05-03T09:00:00Z' }],
    ['an expired link', { expiresAt: '2026-05-03T09:00:00Z' }],
  ])('is no matter for %s', (_, change) => {
    expect(isInvitedAlready([{ ...open, ...change }], draft, now)).toBe(false)
  })
})
