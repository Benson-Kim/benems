import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createSupportCase, listSupportCases, resolveBeneficiaryHeader } from './beneficiaryProfileStore'
import { UserFacingError } from './errors'
import { setViewAs } from './session'
import { stubMemoryStorage } from './testStorage'

const BEN = 'BEN-2025-000124'

describe('beneficiary header resolution', () => {
  it('returns null for an unknown beneficiary instead of a placeholder person', () => {
    expect(resolveBeneficiaryHeader('BEN-0000-UNKNOWN')).toBeNull()
    expect(resolveBeneficiaryHeader('')).toBeNull()
    expect(resolveBeneficiaryHeader(undefined)).toBeNull()
  })

  it('resolves a real beneficiary record', () => {
    const header = resolveBeneficiaryHeader(BEN)
    expect(header?.id).toBe(BEN)
    expect(header?.name).toBe('Mercy Achieng')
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
