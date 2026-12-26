import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApiStore, fileFetch, recordFetch, registerAccessEndedHandler } from './apiClient'
import { createAuthApi } from './authApi'
import { signInWithPassword } from './authFlows'
import { chosenAccess, rememberChosenAccess } from './chosenAccess'
import { canSwitchAccess, getSignedInUserSnapshot, setViewAs, signInSession, signOutSession } from './session'
import { queryClient } from './queryClient'

const BASE = 'https://app.test/api/v1'
const LATER = '2099-01-01T00:00:00Z'
const steward = { id: 'G-1', role: 'Records steward', scope_type: 'ORGANIZATION', scope_id: null, scope_ref: '', valid_until: null }
const liaison = { id: 'G-2', role: 'School liaison', scope_type: 'SCHOOL', scope_id: 's1', scope_ref: 'Moi Girls', valid_until: LATER, has_safeguarding_grant: true }
const committee = { id: 'G-3', role: 'Scholarship reviewer', scope_type: 'COMMITTEE', scope_id: 'c1', scope_ref: 'Awards', valid_until: null }
const me = (grants: object[], primary = 'G-1') => ({ id: 'U-1', email: 'amina@kenyahelp.org', display_name: 'Amina', member_id: 'TM-0042', primary_grant_id: primary, grants })
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const answer = (body: unknown, status = 200) => vi.spyOn(globalThis, 'fetch').mockImplementation(() => Promise.resolve(json(body, status)))
const ENDED = { status: 403, error: { code: 'compartment_grant_inactive', message: 'This access is not active.' } }

function memoryStorage(): Storage {
  const kept = new Map<string, string>()
  return {
    get length() {
      return kept.size
    },
    key: (i) => [...kept.keys()][i] ?? null,
    getItem: (k) => kept.get(k) ?? null,
    setItem: (k, v) => void kept.set(k, v),
    removeItem: (k) => void kept.delete(k),
    clear: () => kept.clear(),
  }
}

const api = createAuthApi({ apiMode: true, baseUrl: BASE })

/** A page load starts without a session and with this tab's own storage. */
async function loadPage() {
  const kept = chosenAccess('TM-0042')
  signOutSession()
  if (kept) rememberChosenAccess('TM-0042', kept)
  await api.restoreSession()
}

beforeEach(() => {
  vi.stubGlobal('sessionStorage', memoryStorage())
  vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
})

afterEach(() => {
  signOutSession()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  setViewAs(null)
})

describe('choosing the access to work under', () => {
  it('offers every live grant this version can open, and starts under the primary one', async () => {
    answer(me([steward, liaison, committee, { ...steward, id: 'G-4', role: 'Unheard of' }, { ...steward, id: 'G-5', scope_type: 'PLANET' }, { ...steward, id: 'G-6', valid_until: '2020-01-01T00:00:00Z' }]))
    await loadPage()
    const session = getSignedInUserSnapshot()
    expect(session).toMatchObject({ activeGrantId: 'G-1', role: 'Records steward', accessReplaced: false })
    expect(session.grants.map((c) => c.id)).toEqual(['G-1', 'G-2', 'G-3'])
    expect(session.grants[1]).toEqual({
      id: 'G-2', role: 'School liaison', scopeType: 'SCHOOL', scopeId: 's1', scope: [{ kind: 'SCHOOL', schoolName: 'Moi Girls' }], scopeRef: 'Moi Girls', parentEventRef: '', includeDescendants: false, hasSafeguardingGrant: true, expiresAt: LATER,
    })
  })

  it('works under the chosen grant alone from the next page load, and stays on it when the account is read again', async () => {
    const sent = answer(me([steward, liaison]))
    await loadPage()
    await api.chooseAccess('G-2')
    expect(getSignedInUserSnapshot().activeGrantId).toBe('G-1')
    await loadPage()
    const session = getSignedInUserSnapshot()
    expect(session).toMatchObject({ activeGrantId: 'G-2', role: 'School liaison', scope: [{ kind: 'SCHOOL', schoolName: 'Moi Girls' }], hasSafeguardingGrant: true, grantExpiresAt: LATER, accessReplaced: false })
    await api.refreshIdentity()
    expect(getSignedInUserSnapshot()).toBe(session)
    const named = new Headers(sent.mock.calls.at(-1)?.[1]?.headers).get('X-Active-Grant-Id')
    expect(named).toBe('G-2')
  })

  it('refuses a grant that has ended or was never offered, and keeps the choice as it is', async () => {
    rememberChosenAccess('TM-0042', 'G-1')
    answer(me([steward]))
    await expect(api.chooseAccess('G-2')).rejects.toThrow('That access has ended. Choose another one.')
    expect(chosenAccess('TM-0042')).toBe('G-1')
  })

  it('says so when this browser cannot keep the choice', async () => {
    vi.stubGlobal('sessionStorage', { setItem: () => { throw new Error('blocked') } })
    answer(me([steward, liaison]))
    await expect(api.chooseAccess('G-2')).rejects.toThrow(/Allow site data/)
  })

  it('starts a new sign-in under the primary grant, and stays there on the next reload', async () => {
    rememberChosenAccess('TM-0042', 'G-2')
    answer(me([steward, liaison]))
    await signInWithPassword(api, 'amina@kenyahelp.org', 'yyyyyyyyyyyyyy')
    await loadPage()
    expect(getSignedInUserSnapshot()).toMatchObject({ activeGrantId: 'G-1', accessReplaced: false })
  })

  it('forgets the choice at sign-out, so the next person starts afresh', async () => {
    answer(me([steward, liaison]))
    await loadPage()
    await api.chooseAccess('G-2')
    signOutSession()
    expect(chosenAccess('TM-0042')).toBeNull()
  })
})

describe('a choice that ends while another access is in use', () => {
  it('leaves the list, and the records already loaded stay', async () => {
    answer(me([steward, liaison]))
    await loadPage()
    const { sessionEpoch } = getSignedInUserSnapshot()
    queryClient.setQueryData(['schools'], ['Moi Girls'])
    answer(me([steward]))
    await api.refreshIdentity()
    expect(getSignedInUserSnapshot()).toMatchObject({ activeGrantId: 'G-1', sessionEpoch })
    expect(getSignedInUserSnapshot().grants.map((c) => c.id)).toEqual(['G-1'])
    expect(queryClient.getQueryData(['schools'])).toEqual(['Moi Girls'])
  })
})

describe('whether there is something to switch to', () => {
  it('counts only access other than the one in use', async () => {
    answer(me([steward]))
    await loadPage()
    expect(canSwitchAccess(getSignedInUserSnapshot())).toBe(false)
    answer(me([steward, liaison]))
    await loadPage()
    expect(canSwitchAccess(getSignedInUserSnapshot())).toBe(true)
  })
})

describe('access that ends while it is in use', () => {
  it('moves to the primary grant and says that it did', async () => {
    rememberChosenAccess('TM-0042', 'G-2')
    answer(me([steward]))
    await loadPage()
    expect(getSignedInUserSnapshot()).toMatchObject({ activeGrantId: 'G-1', role: 'Records steward', accessReplaced: true })
    expect(chosenAccess('TM-0042')).toBeNull()
  })

  it('says nothing about a choice that another person left in this tab', async () => {
    signOutSession()
    rememberChosenAccess('TM-0099', 'G-2')
    answer(me([steward]))
    await api.restoreSession()
    expect(getSignedInUserSnapshot()).toMatchObject({ activeGrantId: 'G-1', accessReplaced: false })
    expect(chosenAccess('TM-0042')).toBeNull()
  })

  it('moves during the session too, once the account is read again', async () => {
    signInSession({ memberId: 'TM-0042', name: 'Amina', initials: 'A', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], activeGrantId: 'G-2' })
    answer(me([steward]))
    await api.refreshIdentity()
    expect(getSignedInUserSnapshot()).toMatchObject({ activeGrantId: 'G-1', accessReplaced: true })
  })

  it('is noticed on every kind of request, and never for another refusal', async () => {
    const noticed = vi.fn()
    registerAccessEndedHandler(noticed)
    const store = createApiStore('items', BASE, { mode: 'api', writableFields: ['name'] })
    answer(ENDED, 403)
    await store.list().catch(() => undefined)
    await recordFetch(BASE, '/schools')
    await fileFetch(BASE, '/exports/E-1/file')
    expect(noticed).toHaveBeenCalledTimes(3)
    answer({ status: 403, error: { code: 'permission_denied', message: 'No.' } }, 403)
    await store.list().catch(() => undefined)
    await recordFetch(BASE, '/schools')
    expect(noticed).toHaveBeenCalledTimes(3)
  })
})
