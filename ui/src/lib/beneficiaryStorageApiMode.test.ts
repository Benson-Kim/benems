import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { stubMemoryStorage } from './testStorage'

vi.mock('./apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./apiMode')>()),
  apiMode: 'local',
  apiBaseUrl: 'http://127.0.0.1:3001',
  isApiMode: true,
  isServerApiMode: false,
}))

const BEN = 'BEN-2025-000124'

let storage: Map<string, string>

beforeEach(() => {
  vi.resetModules()
  storage = stubMemoryStorage({ 'benems.family.v1': '{"BEN-2025-000124":{"members":[],"notes":[],"documents":[],"primaryContact":"left over"}}' })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('personal data against a server', () => {
  it('refuses family, education, profile and status writes that would never reach the server', async () => {
    const family = await import('./familyStore')
    const profile = await import('./beneficiaryProfileStore')
    const education = await import('./educationStore')
    const status = await import('./statusHistory')

    expect(storage.has('benems.family.v1')).toBe(false)

    const refused = /cannot be saved to the server yet/
    expect(() => family.upsertFamilyMember(BEN, { id: '', name: 'Jane Aunt', initials: 'JA', relationship: 'Aunt' })).toThrow(refused)
    expect(() => profile.addContactLog(BEN, { kind: 'call', date: '2025-05-01', outcome: 'Reached', successful: true, summary: 'Fine', recordedBy: 'Staff' })).toThrow(refused)
    expect(() => education.addAcademicRecord({ id: '', academicYear: '2025', level: 'Form 3', term: 'Term 1' } as never, BEN)).toThrow(refused)
    expect(() => status.recordStatusChange(BEN, { date: '2025-05-01', from: 'Active', to: 'On Hold', staff: 'Staff' })).toThrow(refused)

    expect(family.getFamilyState(BEN).members).toEqual([])
    expect(profile.listContactLogs(BEN)).toHaveLength(0)
    expect([...storage.keys()].filter((k) => /family|education|beneficiaryProfile|statusHistory/.test(k))).toEqual([])
  })

  it('refuses a dated status change before anything is sent', async () => {
    const send = vi.fn()
    vi.stubGlobal('fetch', send)
    const { changeBeneficiaryStatus } = await import('./statusHistory')
    const record = { id: BEN, version: 1, status: 'Active' } as Parameters<typeof changeBeneficiaryStatus>[0]
    await expect(changeBeneficiaryStatus(record, { status: 'On Hold', date: '2025-05-01', reason: 'Moved' })).rejects.toThrow(/Nothing was changed/)
    expect(send).not.toHaveBeenCalled()
  })

  it('never seeds the demo record', async () => {
    const family = await import('./familyStore')
    const education = await import('./educationStore')
    expect(family.getFamilyState('BEN-2025-000123').members).toEqual([])
    expect(education.listAcademicRecords('BEN-2025-000123')).toEqual([])
  })
})
