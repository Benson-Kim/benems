import { afterEach, describe, expect, it, vi } from 'vitest'
import { stubMemoryStorage } from './testStorage'

describe('cross-tab sign-out', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  it('signs this tab out when another tab clears the session, instead of falling back to System Admin', async () => {
    const handlers: ((event: StorageEvent) => void)[] = []
    vi.stubGlobal('window', { addEventListener: (_type: string, fn: (event: StorageEvent) => void) => handlers.push(fn) })
    const storage = stubMemoryStorage({ 'benems.mock.viewAs': '{"role":"Records steward","scope":[{"kind":"ORGANIZATION"}]}' })
    vi.resetModules()
    const { getSignedInUserSnapshot } = await import('./session')
    expect(getSignedInUserSnapshot().role).toBe('Records steward')

    storage.delete('benems.mock.viewAs')
    for (const fn of handlers) fn({ key: 'benems.mock.viewAs', newValue: null } as StorageEvent)

    expect(getSignedInUserSnapshot()).toMatchObject({ authenticated: false, role: '', memberId: '' })
  })

  it.each([['not json', '{role:'], ['an unknown role', '{"role":"Root","scope":[{"kind":"ORGANIZATION"}]}'], ['a wrong shape', '[1,2]']])(
    'opens signed out, not as System Admin, when the stored view-as setting is %s',
    async (_label, raw) => {
      vi.stubGlobal('window', { addEventListener: () => undefined })
      stubMemoryStorage({ 'benems.mock.viewAs': raw })
      vi.resetModules()
      const { getSignedInUserSnapshot } = await import('./session')
      expect(getSignedInUserSnapshot()).toMatchObject({ authenticated: false, role: '' })
    },
  )

  it('signs other tabs out even when no view-as setting was ever stored', async () => {
    const handlers: ((event: StorageEvent) => void)[] = []
    vi.stubGlobal('window', { addEventListener: (_type: string, fn: (event: StorageEvent) => void) => handlers.push(fn) })
    const storage = stubMemoryStorage()
    vi.resetModules()
    const session = await import('./session')
    expect(session.getSignedInUserSnapshot().authenticated).toBe(true)

    session.signOutSession()
    const marker = storage.get('benems.session.signedOut')
    expect(marker).toBeTruthy()

    session.signInSession({ memberId: 'TM-0042', name: 'Amina Wanjiru', initials: 'AW', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
    for (const fn of handlers) fn({ key: 'benems.session.signedOut', newValue: marker } as StorageEvent)
    expect(session.getSignedInUserSnapshot()).toMatchObject({ authenticated: false, role: '' })

    session.signOutSession()
    expect(storage.get('benems.session.signedOut')).not.toBe(marker)
  })
})
