import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  beneficiariesAtSchool,
  beneficiaryColleges,
  beneficiaryListParams,
  beneficiarySchools,
  fetchBeneficiaries,
  fetchBeneficiary,
  readBeneficiaryListParams,
} from './beneficiaryList'
import { setViewAs } from './session'
import { stubMemoryStorage } from './testStorage'

describe('readBeneficiaryListParams', () => {
  it('reconciles incompatible stage and school query parameters', () => {
    const collegeWithSecondary = new URLSearchParams({
      stage: 'College student',
      school: beneficiarySchools[0],
    })
    expect(readBeneficiaryListParams(collegeWithSecondary).filters.school).toBe('all')

    const secondaryWithCollege = new URLSearchParams({
      stage: 'Secondary student',
      school: beneficiaryColleges[0],
    })
    expect(readBeneficiaryListParams(secondaryWithCollege).filters.school).toBe('all')

    const validCollege = new URLSearchParams({
      stage: 'College student',
      school: beneficiaryColleges[0],
    })
    expect(readBeneficiaryListParams(validCollege).filters.school).toBe(beneficiaryColleges[0])
  })

  it('rejects non-safe or non-positive page numbers', () => {
    expect(readBeneficiaryListParams(new URLSearchParams({ page: '0' })).page).toBe(1)
    expect(readBeneficiaryListParams(new URLSearchParams({ page: '-3' })).page).toBe(1)
    expect(readBeneficiaryListParams(new URLSearchParams({ page: '1.5' })).page).toBe(1)
    expect(readBeneficiaryListParams(new URLSearchParams({ page: '999999999999999999999' })).page).toBe(1)
    expect(readBeneficiaryListParams(new URLSearchParams({ page: '3' })).page).toBe(3)
  })

  it('round-trips filters and page cleanly via beneficiaryListParams', () => {
    const params = beneficiaryListParams(
      { search: 'Kamau', stage: 'Secondary student', status: 'Active', school: beneficiarySchools[0], archived: true },
      2,
    )
    expect(readBeneficiaryListParams(params)).toEqual({
      filters: { search: 'Kamau', stage: 'Secondary student', status: 'Active', school: beneficiarySchools[0], archived: true },
      page: 2,
    })
  })

  it('builds clean school filter links without dangling question marks', () => {
    expect(beneficiariesAtSchool('')).toBe('/beneficiaries')
    expect(beneficiariesAtSchool('   ')).toBe('/beneficiaries')
    expect(beneficiariesAtSchool('all')).toBe('/beneficiaries')
    expect(beneficiariesAtSchool(beneficiarySchools[0])).toContain('/beneficiaries?school=')
  })
})

describe('beneficiary school scope', () => {
  afterEach(() => {
    setViewAs(null)
    vi.unstubAllGlobals()
  })

  it('limits a school-scoped actor to beneficiaries at their schools', async () => {
    stubMemoryStorage()
    setViewAs({ role: 'Records steward', scope: [{ kind: 'SCHOOL', schoolName: 'Kaaga Girls' }] })
    const page = await fetchBeneficiaries({ search: '', stage: 'all', status: 'all', school: 'all', archived: false, page: 1, pageSize: 100 })
    expect(page.total).toBeGreaterThan(0)
    expect(page.rows.every((b) => b.school === 'Kaaga Girls')).toBe(true)
    expect(await fetchBeneficiary('BEN-2025-000124')).not.toBeNull()
    expect(await fetchBeneficiary('BEN-2025-000123')).toBeNull()
  })
})
