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
})
