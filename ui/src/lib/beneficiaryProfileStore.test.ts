import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  addProfileActivity,
  addSelfServiceDocument,
  createSupportCase,
  hasHiddenOpenSupportCases,
  listBeneficiaryDocuments,
  listSupportCases,
  openSupportCaseCount,
  purgeBeneficiaryProfile,
  resetBeneficiaryProfileStore,
  resolveBeneficiaryHeader,
} from './beneficiaryProfileStore'
import { purgeEducationBucket, resetEducationStore } from './educationStore'
import { getFamilyState, purgeFamilyState, resetFamilyStore, upsertFamilyMember } from './familyStore'
import { purgeStatusHistory, resetStatusHistory } from './statusHistory'
import { surveyGraduates } from './surveys'
import { UserFacingError } from './errors'
import { setViewAs, signInSession } from './session'
import { stubMemoryStorage } from './testStorage'

const BEN = 'BEN-2025-000124'

describe('beneficiary header resolution', () => {
  it('returns null for an unknown beneficiary instead of a placeholder person', () => {
    expect(resolveBeneficiaryHeader('BEN-0000-UNKNOWN')).toBeNull()
    expect(resolveBeneficiaryHeader('')).toBeNull()
    expect(resolveBeneficiaryHeader(undefined)).toBeNull()
  })

  it('hides the profile header from an actor without Beneficiaries access', () => {
    setViewAs({ role: 'School liaison', scope: [{ kind: 'ORGANIZATION' }] })
    expect(resolveBeneficiaryHeader(BEN)).toBeNull()
    setViewAs(null)
  })

  it('resolves a real beneficiary record', () => {
    const header = resolveBeneficiaryHeader(BEN)
    expect(header?.id).toBe(BEN)
    expect(header?.name).toBe('Mercy Achieng')
  })

  it('says so when nobody has reached the person yet', () => {
    const lastContact = (id: string) => resolveBeneficiaryHeader(id)?.info.find((i) => i.label === 'Last Contact')?.value
    expect(lastContact('KH-0412')).toBe('No contact yet')
    expect(lastContact(BEN)).toBe('22 Apr 2025')
  })
})

describe('safeguarding support cases', () => {
  beforeEach(() => {
    stubMemoryStorage()
  })
  afterEach(() => {
    setViewAs(null)
    vi.unstubAllGlobals()
  })

  it('needs a safeguarding grant or the focal point role, with no System Admin bypass', () => {
    expect(() => createSupportCase(BEN, { caseType: 'Safeguarding concern', description: 'Reported', createdBy: 'Admin' })).toThrow(
      UserFacingError,
    )

    setViewAs({ role: 'Safeguarding focal point', scope: [{ kind: 'ORGANIZATION' }] })
    createSupportCase(BEN, { caseType: 'Safeguarding concern', description: 'Reported', createdBy: 'Focal' })
    createSupportCase(BEN, { caseType: 'School fees', description: 'Fees owed', createdBy: 'Focal' })
    expect(listSupportCases(BEN).map((c) => c.caseType).sort()).toEqual(['Safeguarding concern', 'School fees'])

    setViewAs(null)
    expect(listSupportCases(BEN).map((c) => c.caseType)).toEqual(['School fees'])
  })
})

describe('open support case count', () => {
  beforeEach(() => {
    stubMemoryStorage()
    setViewAs({ role: 'Safeguarding focal point', scope: [{ kind: 'ORGANIZATION' }] })
    createSupportCase(BEN, { caseType: 'Safeguarding concern', description: 'Reported', createdBy: 'Focal' })
    createSupportCase(BEN, { caseType: 'School fees', description: 'Fees owed', createdBy: 'Focal' })
  })
  afterEach(() => {
    setViewAs(null)
    vi.unstubAllGlobals()
  })

  it('counts safeguarding cases only for an actor with a safeguarding grant', () => {
    expect(openSupportCaseCount(BEN)).toBe(2)
    setViewAs(null)
    expect(openSupportCaseCount(BEN)).toBe(1)
    expect(hasHiddenOpenSupportCases(BEN)).toBe(true)
  })

  it('counts nothing for an actor without support case access', () => {
    setViewAs({ role: 'School liaison', scope: [{ kind: 'ORGANIZATION' }] })
    expect(openSupportCaseCount(BEN)).toBe(0)
  })

  it('reads the safeguarding grant from the signed-in session', () => {
    const signInAdmin = (hasSafeguardingGrant: boolean) =>
      signInSession({ memberId: 'TM-01', name: 'Admin', initials: 'AD', role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }], hasSafeguardingGrant })
    signInAdmin(true)
    expect(openSupportCaseCount(BEN)).toBe(2)
    expect(hasHiddenOpenSupportCases(BEN)).toBe(false)
    signInAdmin(false)
    expect(openSupportCaseCount(BEN)).toBe(1)
  })

  it('says nothing about hidden cases to an actor who cannot read the beneficiary', () => {
    setViewAs({ role: 'School liaison', scope: [{ kind: 'ORGANIZATION' }] })
    expect(hasHiddenOpenSupportCases(BEN)).toBe(false)
    setViewAs({ role: 'Records steward', scope: [{ kind: 'SCHOOL', schoolName: 'Kaaga Boys' }] })
    expect(hasHiddenOpenSupportCases(BEN)).toBe(false)
  })
})

describe('portal preview writes', () => {
  beforeEach(() => {
    stubMemoryStorage()
  })
  afterEach(() => {
    setViewAs(null)
    vi.unstubAllGlobals()
  })

  it('refuses a self-service document from a staff member previewing the portal', () => {
    const graduateId = surveyGraduates()[0].id
    setViewAs({ role: 'Leadership coordinator', scope: [{ kind: 'ORGANIZATION' }] })
    expect(() =>
      addSelfServiceDocument(graduateId, { name: 'Transcript', category: 'Academic', uploadedBy: 'Staff', date: '1 Jan 2026', size: '1 KB' }),
    ).toThrow(/read-only/)
    expect(listBeneficiaryDocuments(graduateId)).toEqual([])
  })

  it('refuses an activity entry from staff who are neither the graduate nor allowed to edit the record', () => {
    const graduateId = surveyGraduates()[0].id
    setViewAs({ role: 'Scholarship reviewer', scope: [{ kind: 'ORGANIZATION' }] })
    expect(() => addProfileActivity(graduateId, { date: '2026-01-01', title: 'Uploaded', actor: 'Staff' })).toThrow(UserFacingError)
  })
})

describe('destructive purges and resets', () => {
  beforeEach(() => {
    stubMemoryStorage()
  })
  afterEach(() => {
    setViewAs(null)
    vi.unstubAllGlobals()
  })

  it('refuse without the delete or reset permission', () => {
    setViewAs({ role: 'Scholarship coordinator', scope: [{ kind: 'ORGANIZATION' }] })
    for (const purge of [purgeBeneficiaryProfile, purgeFamilyState, purgeEducationBucket, purgeStatusHistory]) {
      expect(() => purge(BEN)).toThrow(UserFacingError)
    }
    for (const reset of [resetBeneficiaryProfileStore, resetFamilyStore, resetEducationStore, resetStatusHistory]) {
      expect(() => reset()).toThrow(UserFacingError)
    }
  })

  it('purge only the named beneficiary for a permitted actor', () => {
    upsertFamilyMember(BEN, { id: '', name: 'Jane Aunt', initials: 'JA', relationship: 'Aunt' })
    upsertFamilyMember('BEN-2025-000131', { id: '', name: 'Tom Uncle', initials: 'TU', relationship: 'Uncle' })
    purgeFamilyState(BEN)
    expect(getFamilyState(BEN).members).toEqual([])
    expect(getFamilyState('BEN-2025-000131').members.map((m) => m.name)).toEqual(['Tom Uncle'])
  })
})
