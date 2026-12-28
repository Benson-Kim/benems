import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { StepUpRequiredError, UserFacingError } from './errors'
import { beneficiaryStore, fetchBeneficiaries } from './beneficiaryList'
import { buildDownload, toJson } from './download'
import { fetchEducationProgress } from './educationProgress'
import { fetchEngagements } from './engagement'
import { resetMockData } from './mockStore'
import { fetchReportFile, fetchReports, fetchReportSummary } from './reports'
import { fetchSchools } from './schools'
import { fetchVolunteers } from './volunteers'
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

describe('report files match the pages they come from', () => {
  const all = { search: '', page: 1, pageSize: 1000 }
  const reportIds = ['RPT-01', 'RPT-02', 'RPT-03', 'RPT-04', 'RPT-05', 'RPT-06']
  const people = [
    ['every school', [{ kind: 'ORGANIZATION' as const }]],
    ['one school', [{ kind: 'SCHOOL' as const, schoolName: SCHOOL }]],
  ] as const

  const tableOf = async (id: string) => {
    const file = await fetchReportFile(id)
    if (!file) throw new Error(`${id} is not open to this role`)
    return file.table
  }
  const column = async (id: string, name: string) => {
    const { header, rows } = await tableOf(id)
    expect(header).toContain(name)
    return rows.map((r) => r[header.indexOf(name)]).toSorted()
  }

  afterEach(() => {
    setViewAs(null)
    resetMockData()
  })

  it.each(people)('for a reader of %s', async (_, scope) => {
    setViewAs({ role: 'Records steward', scope: [...scope] })
    await stepUp()
    const roster = await fetchBeneficiaries({ ...all, stage: 'all', status: 'all', school: 'all', archived: false })
    const progress = await fetchEducationProgress({ ...all, school: 'all', trend: 'all', reportCard: 'all' })
    const engagements = await fetchEngagements({ ...all, type: 'all', staff: 'all' })
    const schools = await fetchSchools({ ...all, county: 'all', category: 'all' })
    expect(roster.rows.length).toBeGreaterThan(0)

    expect(await column('RPT-01', 'ID')).toEqual(roster.rows.map((b) => b.id).toSorted())
    expect(await column('RPT-02', 'ID')).toEqual(progress.rows.map((r) => r.beneficiary.id).toSorted())
    expect(await column('RPT-03', 'ID')).toEqual(progress.rows.filter((r) => r.reportCard === 'Missing').map((r) => r.beneficiary.id).toSorted())
    expect(await column('RPT-04', 'Summary')).toEqual(engagements.rows.map((e) => e.summary).toSorted())
    expect(await column('RPT-06', 'School')).toEqual(schools.rows.map((s) => s.name).toSorted())

    const { rows: listed } = await fetchReports({ ...all, area: 'all' })
    for (const report of listed) expect((await tableOf(report.id)).rows).toHaveLength(report.records)
  })

  it('lists every volunteer for the whole organization', async () => {
    const volunteers = await fetchVolunteers({ ...all, role: 'all', status: 'all' } as Parameters<typeof fetchVolunteers>[0])
    await stepUp()
    expect(await column('RPT-05', 'ID')).toEqual(volunteers.rows.map((v) => v.id).toSorted())
  })

  it('write dates as the pages do, and say when nobody has been reached', async () => {
    beneficiaryStore.create({ name: 'Never Reached', initials: 'NR', stage: 'Secondary student', school: SCHOOL, level: 'Form 1', county: 'Meru', caseOwner: '', status: 'Active', lastContact: 'No contact yet' })
    await stepUp()
    const shownDate = /^\d{2} [A-Z][a-z]{2,3} \d{4}$/
    const contacts = [...(await column('RPT-01', 'Last Contact')), ...(await column('RPT-03', 'Last Contact'))].map(String)
    expect(contacts.filter((c) => c !== 'No contact yet' && !shownDate.test(c))).toEqual([])

    const roster = await tableOf('RPT-01')
    const graduate = roster.rows.find((r) => r[0] === 'KH-0412')
    expect(graduate?.[roster.header.indexOf('Last Contact')]).toBe('No contact yet')

    expect((await column('RPT-04', 'Date')).filter((d) => !shownDate.test(String(d)))).toEqual([])
    const lastEngagements = await column('RPT-05', 'Last Engagement')
    expect(lastEngagements).toContain('22 Apr 2025')
    expect(lastEngagements.filter((d) => d !== null && !shownDate.test(String(d)))).toEqual([])
  })

  it('never hand a spreadsheet a formula, in any report', async () => {
    const person = { initials: 'SF', stage: 'Secondary student', school: SCHOOL, level: 'Form 1', status: 'Active', lastContact: 'No contact yet' } as const
    beneficiaryStore.create({ ...person, name: '=HYPERLINK("http://example.test")', county: '+254', caseOwner: '-1+1' })
    beneficiaryStore.create({ ...person, name: '@SUM(A1)', county: '\t=1+1', caseOwner: '\u200b' })
    await stepUp()
    for (const id of reportIds) {
      const file = await fetchReportFile(id)
      if (!file) throw new Error(`${id} is not open to this role`)
      const csv = await buildDownload(file, 'csv').blob.text()
      expect(csv.split(/[,\r\n]/).filter((cell) => /^"?\s*[=+@]/.test(cell))).toEqual([])
      expect(JSON.parse(toJson(file.table))).toHaveLength(file.table.rows.length)
    }
    expect(await buildDownload((await fetchReportFile('RPT-01'))!, 'csv').blob.text()).toContain(`"'=HYPERLINK(""http://example.test"")"`)
  })
})
