import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { removeAcademicRecord, saveAcademicRecord } from '@/features/education/educationRecords'
import { listAcademicRecords } from './educationStore'
import { deactivateMember, loadFamily, saveFamilyMember } from '@/features/beneficiaries/familyRecords'
import { getFamilyState } from './familyStore'
import { setViewAs } from './session'
import { stubMemoryStorage } from './testStorage'

const DEMO = 'BEN-2025-000123'

beforeEach(() => {
  stubMemoryStorage()
  setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
  vi.stubGlobal('fetch', () => {
    throw new Error('The demo must not call a server.')
  })
})

afterEach(() => {
  setViewAs(null)
  vi.unstubAllGlobals()
})

describe('family and academic saves in the demo', () => {
  it('stay in this browser', async () => {
    await loadFamily(DEMO)
    await saveFamilyMember(DEMO, { id: 'fm-x', name: 'Rose Parent', initials: 'RP', relationship: 'Aunt', status: 'Active' }, null)
    const added = getFamilyState(DEMO).members.find((m) => m.id === 'fm-x')
    expect(added?.name).toBe('Rose Parent')
    await deactivateMember(DEMO, added!, 'Moved away')
    expect(getFamilyState(DEMO).members.find((m) => m.id === 'fm-x')?.status).toBe('Inactive')
  })

  it('add, change and delete a term', async () => {
    const [first] = listAcademicRecords(DEMO)
    const id = await saveAcademicRecord(DEMO, { ...first, id: 'ar-x', academicYear: '2024', term: 'Term 3' }, { reason: '' })
    const added = listAcademicRecords(DEMO).find((r) => r.id === id)!
    expect(added).toMatchObject({ academicYear: '2024', term: 'Term 3' })
    await expect(saveAcademicRecord(DEMO, { ...added, averageGrade: 'A' }, { replaces: added, reason: '' })).resolves.toBe(id)
    expect(listAcademicRecords(DEMO).find((r) => r.id === id)?.averageGrade).toBe('A')
    await removeAcademicRecord(DEMO, added, '')
    expect(listAcademicRecords(DEMO).some((r) => r.id === id)).toBe(false)
  })
})
