import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { serverRequest } from './apiClient'
import { chosenAccess } from './chosenAccess'
import { compartmentSignal, connectPerCompartment, switchTabCompartment } from './compartment'
import { queryClient } from './queryClient'
import { scopedQueryKey } from './scopedQueryKey'
import { getSignedInUserSnapshot, signInSession, signOutSession, type ClientGrant } from './session'
import { stubMemoryStorage } from './testStorage'

vi.mock('./apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const grant = (id: string, scopeId: string): ClientGrant => ({
  id, role: 'Committee member', scopeType: 'COMMITTEE', scopeId, scope: [], scopeRef: scopeId, parentEventRef: '', includeDescendants: false, hasSafeguardingGrant: false, expiresAt: null,
})
const signIn = () =>
  signInSession({
    memberId: 'm-1', accountId: 'a-1', name: 'Amani Test', initials: 'AT', role: 'Committee member', scope: [], activeGrantId: 'g-1', grants: [grant('g-1', 'audit'), grant('g-2', 'schools')],
  })
const json = (body: unknown) => new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })

beforeEach(() => {
  stubMemoryStorage()
  signIn()
})
afterEach(() => {
  signOutSession()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('moving a tab to other access', () => {
  it('works under it from the next request on, and remembers it for this tab', async () => {
    const sent = vi.spyOn(globalThis, 'fetch').mockImplementation(() => Promise.resolve(json({})))
    await serverRequest('/workspaces/mine')
    switchTabCompartment('g-2')
    await serverRequest('/workspaces/mine')
    expect(sent.mock.calls.map(([, init]) => new Headers(init?.headers).get('X-Active-Grant-Id'))).toEqual(['g-1', 'g-2'])
    expect(chosenAccess('m-1')).toBe('g-2')
  })

  it('stops what is still being asked under the old one', async () => {
    let asked: AbortSignal | null | undefined
    vi.spyOn(globalThis, 'fetch').mockImplementation((_, init) => {
      asked = init?.signal
      return new Promise((_resolve, reject) => init?.signal?.addEventListener('abort', () => reject(init.signal?.reason)))
    })
    const load = serverRequest('/workspaces/w-1/motions')
    await vi.waitFor(() => expect(asked).toBeDefined())
    switchTabCompartment('g-2')
    await expect(load).rejects.toThrow('your access changed')
    expect(asked?.aborted).toBe(true)
  })

  it('drops an answer that arrives anyway', async () => {
    let answer: (response: Response) => void = () => undefined
    vi.spyOn(globalThis, 'fetch').mockImplementation(() => new Promise((resolve) => { answer = resolve }))
    const load = serverRequest('/workspaces/w-1/motions')
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledOnce())
    switchTabCompartment('g-2')
    answer(json({ items: ['from the other committee'] }))
    await expect(load).rejects.toThrow('your access changed')
  })

  it('leaves nothing cached from the old one', () => {
    const key = scopedQueryKey(getSignedInUserSnapshot(), 'workspaces', 'motions')
    queryClient.setQueryData(key, ['secret'])
    switchTabCompartment('g-2')
    expect(queryClient.getQueryData(key)).toBeUndefined()
    expect(scopedQueryKey(getSignedInUserSnapshot(), 'workspaces', 'motions')).not.toEqual(key)
  })

  it('refuses access that is not among the person’s own', () => {
    const before = getSignedInUserSnapshot()
    expect(() => switchTabCompartment('g-9')).toThrow('That access has ended')
    expect(getSignedInUserSnapshot()).toBe(before)
  })

  it('changes nothing when the choice cannot be kept for a reload', () => {
    vi.stubGlobal('sessionStorage', { getItem: () => null, setItem: () => { throw new Error('blocked') }, removeItem: () => undefined })
    expect(() => switchTabCompartment('g-2')).toThrow('Allow site data')
    expect(getSignedInUserSnapshot().activeGrantId).toBe('g-1')
  })

  it('reaches no other tab', async () => {
    const here = switchTabCompartment
    vi.resetModules()
    const other = { ...(await import('./session')), ...(await import('./compartment')) }
    other.signInSession(getIdentity())
    here('g-2')
    expect(other.getSignedInUserSnapshot().activeGrantId).toBe('g-1')
    expect(other.compartmentSignal().aborted).toBe(false)
  })
})

const getIdentity = () => {
  const { memberId, accountId, name, initials, role, scope, activeGrantId, grants } = getSignedInUserSnapshot()
  return { memberId, accountId, name, initials, role, scope, activeGrantId, grants }
}

describe('a live connection', () => {
  it('closes with the access it was opened under and opens again under the next', () => {
    const events: string[] = []
    const end = connectPerCompartment((id) => {
      events.push(`open ${id}`)
      return () => events.push(`close ${id}`)
    })
    switchTabCompartment('g-2')
    signOutSession()
    expect(events).toEqual(['open g-1', 'close g-1', 'open g-2', 'close g-2'])
    signIn()
    expect(events.at(-1)).toBe('open g-1')
    end()
    switchTabCompartment('g-2')
    expect(events).toHaveLength(6)
    expect(events.at(-1)).toBe('close g-1')
  })

  it('hands every request the signal of the access in use', () => {
    const first = compartmentSignal()
    switchTabCompartment('g-2')
    expect([first.aborted, compartmentSignal().aborted]).toEqual([true, false])
  })
})
