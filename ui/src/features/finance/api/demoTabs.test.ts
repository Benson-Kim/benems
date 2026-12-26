import { afterEach, expect, it, vi } from 'vitest'
import { authApi } from '@/lib/authApi'
import { signInSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { demoFinanceApi } from './demoAdapter'

type StorageListener = (event: StorageEvent) => void

// The stores start listening while they load, so the window has to exist before the import above runs.
const onStorage = vi.hoisted(() => {
  const listeners = new Set<StorageListener>()
  vi.stubGlobal('window', {
    addEventListener: (type: string, listener: StorageListener) => void (type === 'storage' && listeners.add(listener)),
    removeEventListener: () => undefined,
  })
  return listeners
})

afterEach(() => {
  vi.unstubAllGlobals()
})

it('takes a deposit on top of the balance another tab has just saved', async () => {
  const saved = stubMemoryStorage()
  signInSession({ memberId: 'VOL-001', name: 'Amani Test', initials: 'AT', role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
  await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
  await demoFinanceApi.deposit('FP-001', { amount_minor: 100, reference: '' }, { key: 'first' })

  const storageKey = 'benems.mock.fundPools'
  const stored = JSON.parse(saved.get(storageKey) ?? '{}') as { records: { id: string; version: number; balance_minor: number }[] }
  const theirs = stored.records.find((record) => record.id === 'FP-001')
  if (!theirs) throw new Error('The pool was not saved')
  theirs.version += 1
  theirs.balance_minor = 5000
  saved.set(storageKey, JSON.stringify(stored))
  for (const listener of onStorage) listener({ key: storageKey } as StorageEvent)

  await expect(demoFinanceApi.deposit('FP-001', { amount_minor: 100, reference: '' }, { key: 'second' })).resolves.toMatchObject({ balance_minor: 5100 })
})
