import { afterEach, describe, expect, it, vi } from 'vitest'
import { stubMemoryStorage } from './testStorage'
import type { AsyncStore } from './apiClient'
import type { StoredRecord } from './storeTypes'

interface Row extends StoredRecord {
  name: string
}

const SIGNED_OUT = '{"authenticated":false}'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.resetModules()
})

describe('cross-tab sign-out never elevates another tab', () => {
  it('a tab opened after sign-out starts signed out instead of as the demo System Admin', async () => {
    stubMemoryStorage({ 'benems.mock.viewAs': SIGNED_OUT })
    vi.resetModules()
    const { getSignedInUserSnapshot } = await import('./session')
    expect(getSignedInUserSnapshot()).toMatchObject({ authStatus: 'unauthenticated', authenticated: false, role: '' })
  })

  it('a signed-in tab that receives the signed-out marker signs out', async () => {
    const handlers: ((event: StorageEvent) => void)[] = []
    vi.stubGlobal('window', { addEventListener: (_t: string, fn: (event: StorageEvent) => void) => handlers.push(fn) })
    stubMemoryStorage({ 'benems.mock.viewAs': '{"role":"Records steward","scope":[{"kind":"ORGANIZATION"}]}' })
    vi.resetModules()
    const { getSignedInUserSnapshot } = await import('./session')
    expect(getSignedInUserSnapshot().authenticated).toBe(true)

    for (const fn of handlers) fn({ key: 'benems.mock.viewAs', newValue: SIGNED_OUT } as StorageEvent)
    expect(getSignedInUserSnapshot()).toMatchObject({ authenticated: false, role: '' })
  })

  it('a signed-out tab is never signed back in by a role change in another tab', async () => {
    const handlers: ((event: StorageEvent) => void)[] = []
    vi.stubGlobal('window', { addEventListener: (_t: string, fn: (event: StorageEvent) => void) => handlers.push(fn) })
    stubMemoryStorage({ 'benems.mock.viewAs': SIGNED_OUT })
    vi.resetModules()
    const { getSignedInUserSnapshot } = await import('./session')
    for (const fn of handlers) fn({ key: 'benems.mock.viewAs', newValue: '{"role":"System Admin","scope":[{"kind":"ORGANIZATION"}]}' } as StorageEvent)
    expect(getSignedInUserSnapshot().authenticated).toBe(false)
  })

  it('signing in again replaces the marker so a reload keeps the session', async () => {
    const storage = stubMemoryStorage({ 'benems.mock.viewAs': SIGNED_OUT })
    vi.resetModules()
    const { signInSession } = await import('./session')
    signInSession({ memberId: 'TM-0042', name: 'Amina', initials: 'AW', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    expect(JSON.parse(storage.get('benems.mock.viewAs') ?? 'null')).toMatchObject({ role: 'Records steward' })
  })
})

describe('session epoch', () => {
  it('increases on every sign-out, so listeners run even when nobody was signed in', async () => {
    stubMemoryStorage()
    vi.resetModules()
    const { getSignedInUserSnapshot, signOutSession, subscribeSession, sessionIdentityKey } = await import('./session')
    const signedInKey = sessionIdentityKey(getSignedInUserSnapshot())
    const listener = vi.fn()
    subscribeSession(listener)
    signOutSession()
    const first = getSignedInUserSnapshot().sessionEpoch
    signOutSession()
    expect(getSignedInUserSnapshot().sessionEpoch).toBeGreaterThan(first)
    expect(listener).toHaveBeenCalledTimes(2)
    expect(sessionIdentityKey(getSignedInUserSnapshot())).not.toBe(signedInKey)
  })

  it('loading and unauthenticated states carry no identity', async () => {
    stubMemoryStorage()
    vi.resetModules()
    const { getSignedInUserSnapshot, setSessionLoading, setSessionUnauthenticated } = await import('./session')
    setSessionLoading()
    expect(getSignedInUserSnapshot()).toMatchObject({ authStatus: 'loading', authenticated: false, role: '', memberId: '' })
    setSessionUnauthenticated()
    expect(getSignedInUserSnapshot()).toMatchObject({ authStatus: 'unauthenticated', authenticated: false })
  })
})

describe('record stores forget the previous person', () => {
  const remoteWith = (rows: Row[], gate?: Promise<void>): AsyncStore<Row> => ({
    list: async () => {
      await gate
      return rows
    },
    get: async (id) => rows.find((r) => r.id === id) ?? null,
    create: async (draft, id) => ({ ...draft, id: id ?? 'SRV-1', version: 1, archivedAt: null }) as Row,
    update: async () => rows[0],
    archive: async () => rows[0],
    restore: async () => rows[0],
    remove: async () => undefined,
  })

  it('empties in-memory records on sign-out', async () => {
    stubMemoryStorage()
    vi.resetModules()
    const { createMockStore } = await import('./mockStore')
    const { signOutSession } = await import('./session')
    await import('./queryClient')
    const store = createMockStore<Row>({ key: 'rows', revision: 1, seed: [], nextId: () => 'X', apiStore: remoteWith([{ id: 'R-1', version: 1, archivedAt: null, name: 'Private' }]) })
    await store.refresh()
    expect(store.list()).toHaveLength(1)
    signOutSession()
    expect(store.list()).toEqual([])
  })

  it('a fetch started before sign-out cannot refill the store afterwards', async () => {
    stubMemoryStorage()
    vi.resetModules()
    const { createMockStore, clearAllInMemoryStores } = await import('./mockStore')
    let release = () => {}
    const gate = new Promise<void>((resolve) => (release = resolve))
    const store = createMockStore<Row>({ key: 'rows', revision: 1, seed: [], nextId: () => 'X', apiStore: remoteWith([{ id: 'R-1', version: 1, archivedAt: null, name: 'Private' }], gate) })
    const pending = store.refresh()
    clearAllInMemoryStores()
    release()
    await pending
    expect(store.list()).toEqual([])
  })

  it('lets the server assign ids: creates send no id and do not read the collection first', async () => {
    stubMemoryStorage()
    vi.resetModules()
    const { createMockStore } = await import('./mockStore')
    const remote = remoteWith([])
    const list = vi.spyOn(remote, 'list')
    const create = vi.spyOn(remote, 'create')
    const nextId = vi.fn(() => 'CLIENT-1')
    const store = createMockStore<Row>({ key: 'rows', revision: 1, seed: [], nextId, apiStore: remote, serverAssignsIds: true })
    const created = await store.createAsync({ name: 'New' } as never)
    expect(created.id).toBe('SRV-1')
    expect(create).toHaveBeenCalledWith({ name: 'New' }, undefined, undefined)
    expect(list).not.toHaveBeenCalled()
    expect(nextId).not.toHaveBeenCalled()
  })
})
