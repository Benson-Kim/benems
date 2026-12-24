import { afterEach, expect, it, vi } from 'vitest'
import { stubMemoryStorage } from '@/lib/testStorage'
import { mockStaffApi } from './mockAdapter'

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
  const id = 'APP-25-005'
  const seen = await mockStaffApi.getApplication(id)
  await mockStaffApi.moveApplication(id, { action: 'REQUEST_INFORMATION', reason: 'Send the fee statement.' }, { key: 'first', version: seen.version })

  const storageKey = 'benems.mock.scholarshipCases'
  const stored = JSON.parse(saved.get(storageKey) ?? '{}') as { records: { id: string; version: number; course_label: string }[] }
  const theirs = stored.records.find((record) => record.id === id)
  if (!theirs) throw new Error('The case was not saved')
  const mine = theirs.version
  theirs.version += 1
  theirs.course_label = 'Changed in another tab'
  saved.set(storageKey, JSON.stringify(stored))
  for (const listener of onStorage) listener({ key: storageKey } as StorageEvent)

  const withdraw = mockStaffApi.moveApplication(id, { action: 'WITHDRAW', reason: 'Asked to stop.' }, { key: 'late', version: mine })
  await expect(withdraw).rejects.toMatchObject({ name: 'ConflictError' })
  expect((await mockStaffApi.getApplication(id)).course_label).toBe('Changed in another tab')
})
