import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { stubMemoryStorage } from './testStorage'

vi.mock('./apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./apiMode')>()),
  apiMode: 'json-server',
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
  it('keeps family, education, profile and status data in memory only', async () => {
    const family = await import('./familyStore')
    const profile = await import('./beneficiaryProfileStore')
    const education = await import('./educationStore')
    const status = await import('./statusHistory')

    expect(storage.has('benems.family.v1')).toBe(false)

    family.upsertFamilyMember(BEN, { id: '', name: 'Jane Aunt', initials: 'JA', relationship: 'Aunt' })
    profile.addContactLog(BEN, { kind: 'call', date: '2025-05-01', outcome: 'Reached', successful: true, summary: 'Fine', recordedBy: 'Staff' })
    education.addAcademicRecord({ id: '', academicYear: '2025', level: 'Form 3', term: 'Term 1' } as never, BEN)
    status.recordStatusChange(BEN, { date: '2025-05-01', from: 'Active', to: 'On Hold', staff: 'Staff' })

    expect(family.getFamilyState(BEN).members.map((m) => m.name)).toEqual(['Jane Aunt'])
    expect(profile.listContactLogs(BEN)).toHaveLength(1)
    expect(education.listAcademicRecords(BEN)).toHaveLength(1)
    expect(await status.fetchStatusHistory(BEN)).toHaveLength(1)
    expect([...storage.keys()].filter((k) => /family|education|beneficiaryProfile|statusHistory/.test(k))).toEqual([])
  })

  it('wipes the in-memory data on every session change', async () => {
    const family = await import('./familyStore')
    const { runSessionTeardown } = await import('./sessionTeardown')
    family.upsertFamilyMember(BEN, { id: '', name: 'Jane Aunt', initials: 'JA', relationship: 'Aunt' })
    runSessionTeardown()
    expect(family.getFamilyState(BEN).members).toEqual([])
  })

  it('never seeds the demo record', async () => {
    const family = await import('./familyStore')
    const education = await import('./educationStore')
    expect(family.getFamilyState('BEN-2025-000123').members).toEqual([])
    expect(education.listAcademicRecords('BEN-2025-000123')).toEqual([])
  })
})
