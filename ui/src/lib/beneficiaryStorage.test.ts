import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { recordKey, toSafeMap } from './beneficiaryStorage'
import { listBeneficiaryDocuments, getBeneficiaryProfileState, addBeneficiaryDocument } from './beneficiaryProfileStore'
import { listAcademicRecords, findAcademicRecord, addAcademicRecord } from './educationStore'
import { UserFacingError } from './errors'
import { getFamilyState, upsertFamilyMember } from './familyStore'
import { setViewAs } from './session'
import { fetchStatusHistory, recordStatusChange } from './statusHistory'
import { stubMemoryStorage } from './testStorage'
import { beneficiaryStore } from './beneficiaryList'
import type { AcademicRecord } from './educationTypes'

const BEN = 'BEN-2025-000124'
const DEMO = 'BEN-2025-000123'

const member = (name: string) => ({ id: '', name, initials: 'XX', relationship: 'Aunt' })

afterEach(() => {
  setViewAs(null)
  vi.unstubAllGlobals()
})

describe('record keys', () => {
  it('rejects blank and prototype keys', () => {
    expect(recordKey(' BEN-1 ')).toBe('BEN-1')
    for (const bad of ['', '   ', undefined, null, '__proto__', 'constructor', 'prototype', ' __proto__ ']) {
      expect(recordKey(bad)).toBeNull()
    }
  })

  it('hydrates parsed maps without a prototype and drops reserved keys', () => {
    const parsed: unknown = JSON.parse('{"__proto__":{"polluted":true},"constructor":{"x":1},"prototype":1,"BEN-1":{"ok":true}}')
    const map = toSafeMap<{ ok?: boolean }>(parsed)
    expect(Object.getPrototypeOf(map)).toBeNull()
    expect(Object.keys(map)).toEqual(['BEN-1'])
    expect(({} as Record<string, unknown>).polluted).toBeUndefined()
    expect(Object.keys(toSafeMap([1, 2]))).toEqual([])
    expect(Object.keys(toSafeMap('text'))).toEqual([])
  })
})

const injectedFamily = JSON.stringify({
  members: [{ id: 'x', name: 'Injected', initials: 'IN', relationship: 'Other' }],
  notes: [],
  documents: [],
  primaryContact: '',
})

describe('tampered storage', () => {
  beforeEach(() => {
    stubMemoryStorage({
      'benems.family.v1': `{"__proto__":${injectedFamily},"constructor":${injectedFamily}}`,
      'benems.statusHistory.v1': '{"__proto__":[{"id":"x","date":"2025-01-01","from":null,"to":"Active","staff":"x"}]}',
    })
  })

  it('never reads or writes a __proto__ or constructor bucket', async () => {
    expect(getFamilyState('__proto__').members).toEqual([])
    expect(getFamilyState('constructor').members).toEqual([])
    expect(({} as Record<string, unknown>).members).toBeUndefined()
    expect(() => upsertFamilyMember('__proto__', member('Someone'))).toThrow(UserFacingError)
    expect(() => upsertFamilyMember('constructor', member('Someone'))).toThrow(UserFacingError)
    expect(await fetchStatusHistory('__proto__')).toEqual([])
    expect(() => recordStatusChange('__proto__', { date: '2025-01-01', from: null, to: 'Active', staff: 'x' })).toThrow(UserFacingError)
  })

  it('keeps writing ordinary records next to dropped reserved keys', () => {
    upsertFamilyMember(BEN, member('Jane Aunt'))
    expect(getFamilyState(BEN).members.map((m) => m.name)).toEqual(['Jane Aunt'])
    const stored = localStorage.getItem('benems.family.v1') ?? ''
    expect(stored).not.toContain('__proto__')
    expect(stored).not.toContain('Injected')
  })
})

describe('no shared default bucket', () => {
  beforeEach(() => {
    stubMemoryStorage({
      'benems.family.v1': JSON.stringify({
        default: { members: [{ id: 'd', name: 'Default Person', initials: 'DP', relationship: 'Other' }], notes: [], documents: [], primaryContact: 'x' },
      }),
    })
  })

  it('reads nothing and seeds nothing for a missing beneficiary ID', () => {
    for (const id of [undefined, '', '  ']) {
      expect(getFamilyState(id).members).toEqual([])
      expect(getBeneficiaryProfileState(id).documents).toEqual([])
      expect(listBeneficiaryDocuments(id)).toEqual([])
      expect(listAcademicRecords(id)).toEqual([])
    }
    // A bucket stored under an id no beneficiary has is never read back
    expect(getFamilyState('default').members).toEqual([])
  })

  it('reads no family, profile, education or status records for a beneficiary outside the reader’s schools', async () => {
    const target = beneficiaryStore.list().find((b) => b.school.trim() !== '' && !b.archivedAt)!
    upsertFamilyMember(target.id, member('Scoped Aunt'))
    setViewAs({ role: 'Records steward', scope: [{ kind: 'SCHOOL', schoolName: `${target.school} (another)` }] })
    expect(getFamilyState(target.id).members).toEqual([])
    expect(listBeneficiaryDocuments(target.id)).toEqual([])
    expect(listAcademicRecords(target.id)).toEqual([])
    expect(await fetchStatusHistory(target.id)).toEqual([])
    setViewAs({ role: 'Records steward', scope: [{ kind: 'SCHOOL', schoolName: target.school }] })
    expect(getFamilyState(target.id).members.map((m) => m.name)).toContain('Scoped Aunt')
  })

  it('refuses writes without a beneficiary ID instead of filing them under a shared bucket', () => {
    expect(() => upsertFamilyMember(undefined, member('Nobody'))).toThrow(/beneficiary identifier/)
    expect(() => addBeneficiaryDocument(undefined, { name: 'Doc', category: 'Other', uploadedBy: 'x', date: 'x', size: '1 KB' })).toThrow(
      /beneficiary identifier/,
    )
    const record = { id: '', academicYear: '2025', level: 'Form 2', term: 'Term 1' } as AcademicRecord
    expect(() => addAcademicRecord(record, undefined)).toThrow(/beneficiary identifier/)
  })

  it('seeds demo data only for the exact demo record', () => {
    expect(getFamilyState(DEMO).members.length).toBeGreaterThan(0)
    expect(getFamilyState(BEN).members).toEqual([])
    expect(listAcademicRecords(DEMO).length).toBeGreaterThan(0)
    expect(listAcademicRecords(BEN)).toEqual([])
  })
})

describe('academic record school scope', () => {
  beforeEach(() => {
    stubMemoryStorage()
  })

  it('hides a record at a school outside the actor scope', () => {
    const id = listAcademicRecords(DEMO)[0].id
    setViewAs({ role: 'School liaison', scope: [{ kind: 'SCHOOL', schoolName: 'Muthara Mixed Day (MMDSS)' }] })
    expect(findAcademicRecord(id, DEMO)?.beneficiaryId).toBe(DEMO)
    setViewAs({ role: 'School liaison', scope: [{ kind: 'SCHOOL', schoolName: 'Kaaga Girls' }] })
    expect(findAcademicRecord(id, DEMO)).toBeNull()
    expect(findAcademicRecord(id)).toBeNull()
  })
})
