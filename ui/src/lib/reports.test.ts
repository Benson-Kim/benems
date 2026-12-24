import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { StepUpRequiredError, UserFacingError } from './errors'
import { fetchReportFile, fetchReports, fetchReportSummary } from './reports'
import { setViewAs, signInSession } from './session'
import { authApi } from './authApi'

const SCHOOL = 'Muthara Mixed Day (MMDSS)'
const schoolCol = (header: readonly string[], name: string) => header.indexOf(name)

const stepUp = () => authApi.verifyStepUp({ kind: 'totp', code: '123456' })

describe('report downloads', () => {
  beforeEach(stepUp)
  afterEach(() => {
    setViewAs(null)
  })

  it('needs a recent step-up MFA check before any report file, and a role switch clears it', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    await expect(fetchReportFile('RPT-01')).rejects.toBeInstanceOf(StepUpRequiredError)
    await stepUp()
    await expect(fetchReportFile('RPT-01')).resolves.not.toBeNull()
  })

  it('refuses a report file to a Reports role without export permission', async () => {
    setViewAs({ role: 'Content editor', scope: [{ kind: 'ORGANIZATION' }] })
    await stepUp()
    const refusal: unknown = await fetchReportFile('RPT-01').then(() => null, (err: unknown) => err)
    expect(refusal).toBeInstanceOf(UserFacingError)
    expect(refusal).not.toBeInstanceOf(StepUpRequiredError)
    expect((refusal as Error).message).toBe('Your role does not include export permission.')
  })

  it('returns every row to organization scope', async () => {
    const file = await fetchReportFile('RPT-01')
    expect(file).not.toBeNull()
    const schools = new Set(file?.table.rows.map((r) => r[schoolCol(file.table.header, 'School')]))
    expect(schools.size).toBeGreaterThan(1)
  })

  it('limits RPT-01..04 and RPT-06 rows to the schools in a SCHOOL-scoped actor', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'SCHOOL', schoolName: SCHOOL }] })
    await stepUp()
    for (const id of ['RPT-01', 'RPT-02', 'RPT-03']) {
      const file = await fetchReportFile(id)
      expect(file).not.toBeNull()
      const col = schoolCol(file?.table.header ?? [], 'School')
      expect(file?.table.rows.every((r) => r[col] === SCHOOL)).toBe(true)
    }
    const schoolsFile = await fetchReportFile('RPT-06')
    const nameCol = schoolCol(schoolsFile?.table.header ?? [], 'School')
    expect(schoolsFile?.table.rows.every((r) => r[nameCol] === SCHOOL)).toBe(true)

    const engagements = await fetchReportFile('RPT-04')
    const ids = new Set((await fetchReportFile('RPT-01'))?.table.rows.map((r) => r[0]))
    const benCol = schoolCol(engagements?.table.header ?? [], 'Beneficiary ID')
    expect(engagements?.table.rows.every((r) => ids.has(r[benCol]))).toBe(true)
  })

  it('shows a SCHOOL-scoped actor no rows from schools outside the scope, including in counts', async () => {
    const orgSummary = await fetchReportSummary()
    setViewAs({ role: 'Records steward', scope: [{ kind: 'SCHOOL', schoolName: 'No Such School' }] })
    await stepUp()
    const file = await fetchReportFile('RPT-01')
    expect(file?.table.rows).toEqual([])
    const summary = await fetchReportSummary()
    expect(summary.beneficiaries).toBe(0)
    expect(summary.engagements).toBe(0)
    expect(orgSummary.beneficiaries).toBeGreaterThan(0)
    const { rows } = await fetchReports({ search: '', area: 'all', page: 1, pageSize: 50 })
    expect(rows.find((r) => r.id === 'RPT-01')?.records).toBe(0)
  })

  it('gives no report file once the grant has expired, even after a fresh step-up', async () => {
    signInSession({
      memberId: 'TM-REPORTS',
      name: 'Report Reader',
      initials: 'RR',
      role: 'Records steward',
      scope: [{ kind: 'ORGANIZATION' }],
      grantExpiresAt: '2000-01-01T00:00:00Z',
    })
    await stepUp()
    const outcome = await fetchReportFile('RPT-01').catch((err: unknown) => err)
    expect(outcome === null || outcome instanceof UserFacingError).toBe(true)
  })

  it('keeps every school-tied report inside a SCHOOL-scoped actor and gives it no organization-only rows', async () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'SCHOOL', schoolName: 'No Such School' }] })
    await stepUp()
    for (const id of ['RPT-01', 'RPT-02', 'RPT-03', 'RPT-04', 'RPT-05', 'RPT-06']) {
      const file = await fetchReportFile(id)
      expect(file?.table.rows ?? []).toEqual([])
    }
  })
})
