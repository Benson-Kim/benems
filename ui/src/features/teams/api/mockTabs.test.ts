import { afterEach, expect, it, vi } from 'vitest'
import { signInSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { mockTeamsApi } from './mockAdapter'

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

it('refuses a change made against a copy that another tab has since replaced', async () => {
  const saved = stubMemoryStorage()
  signInSession({ memberId: 'VOL-001', name: 'Amani Test', initials: 'AT', role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
  const before = await mockTeamsApi.getDuty('DA-01')
  const mine = await mockTeamsApi.updateDuty('DA-01', { until_date: '2027-01-31' }, { key: 'first', version: before.version })

  const storageKey = 'benems.mock.duties'
  const stored = JSON.parse(saved.get(storageKey) ?? '{}') as { records: { id: string; version: number; until: string }[] }
  const theirs = stored.records.find((record) => record.id === 'DA-01')
  if (!theirs) throw new Error('The duty was not saved')
  theirs.version += 1
  theirs.until = '2027-06-30'
  saved.set(storageKey, JSON.stringify(stored))
  for (const listener of onStorage) listener({ key: storageKey } as StorageEvent)

  const late = mockTeamsApi.updateDuty('DA-01', { until_date: null }, { key: 'late', version: mine.version })
  await expect(late).rejects.toMatchObject({ name: 'ConflictError' })
  expect((await mockTeamsApi.getDuty('DA-01')).until_date).toBe('2027-06-30')
})
