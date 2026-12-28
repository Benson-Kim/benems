import { refreshAllStores } from './mockStore'
import { currentBeneficiaries, lastContactDay, type Page } from './beneficiaryList'
import type { CsvTable } from './csv'
import { fileSlug, type DownloadDoc } from './download'
import { formatDate, orgTodayIso } from './dates'
import { currentTerm, getProgressRows } from './educationProgress'
import { allEngagementRows } from './engagement'
import { actorHasOrgScope, assertAllowed, canAccessSection, isSchoolInActorScope } from './permissions'
import { getSchoolRows } from './schools'
import { authApi } from './authApi'
import { signedInUser } from './session'
import { applySort, type SortState, type SortValue } from './sort'
import { volunteerRows } from './volunteers'

export const reportAreas = ['Beneficiaries', 'Education', 'Engagement', 'Volunteers', 'Schools'] as const
export type ReportArea = (typeof reportAreas)[number]

export interface ReportRow {
  id: string
  name: string
  description: string
  area: ReportArea
  period: string
  records: number
}

export interface ReportQuery {
  search: string
  area: ReportArea | 'all'
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface ReportSummary {
  total: number
  areas: number
  beneficiaries: number
  engagements: number
  reportCardsMissing: number
  /** The day the figures were counted. */
  asOf: string
}

export type ReportFile = DownloadDoc

/** Decides whether rows tied to a school are visible to the signed-in actor. */
type SchoolFilter = (schoolName: string) => boolean

interface ReportDefinition extends Omit<ReportRow, 'records' | 'period'> {
  period: () => string
  /** `inScope` is null for organization scope; volunteer rows have no school and need organization scope. */
  build: (inScope: SchoolFilter | null) => CsvTable
}

const keep = (inScope: SchoolFilter | null, schoolName: string) => inScope === null || inScope(schoolName)

const asOf = () => `As of ${formatDate(orgTodayIso())}`
const term = () => currentTerm

const definitions: readonly ReportDefinition[] = [
  {
    id: 'RPT-01',
    name: 'Beneficiary roster',
    description: 'Every beneficiary with school, level, county, case owner and status.',
    area: 'Beneficiaries',
    period: asOf,
    build: (inScope) => ({
      header: ['ID', 'Name', 'Status', 'School', 'Level', 'County', 'Case Owner', 'Last Contact'],
      rows: currentBeneficiaries().filter((b) => keep(inScope, b.school)).map((b) => [b.id, b.name, b.status, b.school, b.level, b.county, b.caseOwner, lastContactDay(b)]),
    }),
  },
  {
    id: 'RPT-02',
    name: 'Term results',
    description: 'Latest score, grade and change for every beneficiary in school.',
    area: 'Education',
    period: term,
    build: (inScope) => ({
      header: ['ID', 'Name', 'School', 'Term', 'Score', 'Grade', 'Change', 'Trend', 'Report Card'],
      rows: getProgressRows().filter((r) => keep(inScope, r.beneficiary.school)).map(({ beneficiary: b, latest, change, trend, reportCard }) => [
        b.id,
        b.name,
        b.school,
        latest?.term ?? null,
        latest?.score ?? null,
        latest?.grade ?? null,
        change,
        trend,
        reportCard,
      ]),
    }),
  },
  {
    id: 'RPT-03',
    name: 'Missing report cards',
    description: 'Beneficiaries in school whose report card for the term has not arrived.',
    area: 'Education',
    period: term,
    build: (inScope) => ({
      header: ['ID', 'Name', 'School', 'Case Owner', 'Last Contact'],
      rows: getProgressRows().filter((r) => r.reportCard === 'Missing' && keep(inScope, r.beneficiary.school)).map(({ beneficiary: b }) => [b.id, b.name, b.school, b.caseOwner, lastContactDay(b)]),
    }),
  },
  {
    id: 'RPT-04',
    name: 'Engagement log',
    description: 'Every recorded visit, call and mentorship session, newest first.',
    area: 'Engagement',
    period: asOf,
    build: (inScope) => ({
      header: ['Date', 'Type', 'Beneficiary ID', 'Beneficiary', 'Staff', 'Summary'],
      rows: allEngagementRows().filter((e) => keep(inScope, e.beneficiary.school)).map((e) => [formatDate(e.date), e.type, e.beneficiary.id, e.beneficiary.name, e.staff, e.summary]),
    }),
  },
  {
    id: 'RPT-05',
    name: 'Volunteer caseload',
    description: 'Each volunteer with role, status, caseload and last engagement.',
    area: 'Volunteers',
    period: asOf,
    build: (inScope) => ({
      header: ['ID', 'Name', 'Role', 'County', 'Status', 'Caseload', 'Last Engagement'],
      rows: (inScope === null ? volunteerRows() : []).map((v) => [v.id, v.name, v.roles.join(', '), v.county, v.status, v.caseload, v.lastEngagement && formatDate(v.lastEngagement)]),
    }),
  },
  {
    id: 'RPT-06',
    name: 'School enrolment',
    description: 'Partner schools with beneficiaries enrolled, average score and report cards received.',
    area: 'Schools',
    period: term,
    build: (inScope) => ({
      header: ['ID', 'School', 'County', 'Category', 'Type', 'Enrolled', 'Average Score', 'Report Cards Received'],
      rows: getSchoolRows().filter((s) => keep(inScope, s.name)).map((s) => [s.id, s.name, s.county, s.category, s.type, s.enrolled, s.averageScore, s.reportCardsReceived]),
    }),
  },
]

function canAccessReportArea(area: ReportArea): boolean {
  if (!canAccessSection(signedInUser, 'Reports')) return false
  switch (area) {
    case 'Beneficiaries':
    case 'Engagement':
      return canAccessSection(signedInUser, 'Beneficiaries')
    case 'Education':
      return canAccessSection(signedInUser, 'Education')
    case 'Volunteers':
      return canAccessSection(signedInUser, 'Team')
    case 'Schools':
      return canAccessSection(signedInUser, 'Schools')
  }
}

const allowedDefinitions = () => definitions.filter((d) => canAccessReportArea(d.area))

/** Organization scope sees every row; any other actor only rows for the schools in their scope. */
const actorSchoolFilter = (): SchoolFilter | null =>
  actorHasOrgScope(signedInUser) ? null : (schoolName) => isSchoolInActorScope(signedInUser, schoolName)

const buildScoped = (report: ReportDefinition) => report.build(actorSchoolFilter())

const toReportRow = (report: ReportDefinition): ReportRow => ({
  id: report.id,
  name: report.name,
  description: report.description,
  area: report.area,
  period: report.period(),
  records: buildScoped(report).rows.length,
})

const fileBaseFor = (report: ReportDefinition) => `${fileSlug(report.name)}-${orgTodayIso()}`

export async function fetchReportSummary(): Promise<ReportSummary> {
  if (!canAccessSection(signedInUser, 'Reports')) {
    return { total: 0, areas: 0, beneficiaries: 0, engagements: 0, reportCardsMissing: 0, asOf: orgTodayIso() }
  }
  await refreshAllStores()
  const visible = allowedDefinitions()
  const canBen = canAccessSection(signedInUser, 'Beneficiaries')
  const canEdu = canAccessSection(signedInUser, 'Education')
  const inScope = actorSchoolFilter()
  return {
    total: visible.length,
    areas: new Set(visible.map((d) => d.area)).size,
    beneficiaries: canBen ? currentBeneficiaries().filter((b) => keep(inScope, b.school)).length : 0,
    engagements: canBen ? allEngagementRows().filter((e) => keep(inScope, e.beneficiary.school)).length : 0,
    reportCardsMissing: canEdu
      ? getProgressRows().filter((r) => r.reportCard === 'Missing' && keep(inScope, r.beneficiary.school)).length
      : 0,
    asOf: orgTodayIso(),
  }
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const reportSortValues: Record<string, ((d: ReportDefinition) => SortValue) | undefined> = {
  name: (d) => d.name,
  area: (d) => d.area,
  period: (d) => d.period(),
  records: (d) => buildScoped(d).rows.length,
}

export async function fetchReports(query: ReportQuery): Promise<Page<ReportRow>> {
  if (!canAccessSection(signedInUser, 'Reports')) return { rows: [], total: 0 }
  await refreshAllStores()
  const term = query.search.trim().toLowerCase()
  const matches = allowedDefinitions().filter(
    (d) =>
      (query.area === 'all' || d.area === query.area) &&
      (!term || d.name.toLowerCase().includes(term) || d.description.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, reportSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize).map(toReportRow), total: matches.length }
}

export async function fetchReportFile(id: string): Promise<ReportFile | null> {
  if (!canAccessSection(signedInUser, 'Reports')) return null
  assertAllowed(signedInUser, 'export.request', { grantExpiresAt: signedInUser.grantExpiresAt })
  authApi.assertRecentStepUp()
  await refreshAllStores()
  assertAllowed(signedInUser, 'export.request', { grantExpiresAt: signedInUser.grantExpiresAt })
  const report = allowedDefinitions().find((d) => d.id === id)
  return report
    ? { title: report.name, subtitle: `${report.area} · ${report.period()}`, fileBase: fileBaseFor(report), table: buildScoped(report) }
    : null
}
