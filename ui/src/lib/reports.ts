import { currentBeneficiaries, type Page } from './beneficiaryList'
import { toCsv, type CsvTable } from './csv'
import { formatDate } from './dates'
import { currentTerm, progressRows } from './educationProgress'
import { asOfDate, engagementRows } from './engagement'
import { schoolRows } from './schools'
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
}

export interface ReportSummary {
  total: number
  areas: number
  beneficiaries: number
  engagements: number
  reportCardsMissing: number
}

export interface ReportFile {
  fileName: string
  csv: string
}

interface ReportDefinition extends Omit<ReportRow, 'records'> {
  build: () => CsvTable
}

const asOf = `As of ${formatDate(asOfDate)}`
const missingReportCards = progressRows.filter((r) => r.reportCard === 'Missing')

const definitions: readonly ReportDefinition[] = [
  {
    id: 'RPT-01',
    name: 'Beneficiary roster',
    description: 'Every beneficiary with school, level, county, case owner and status.',
    area: 'Beneficiaries',
    period: asOf,
    build: () => ({
      header: ['ID', 'Name', 'Status', 'School', 'Level', 'County', 'Case Owner', 'Last Contact'],
      rows: currentBeneficiaries().map((b) => [b.id, b.name, b.status, b.school, b.level, b.county, b.caseOwner, b.lastContact]),
    }),
  },
  {
    id: 'RPT-02',
    name: 'Term results',
    description: 'Latest score, grade and change for every beneficiary in school.',
    area: 'Education',
    period: currentTerm,
    build: () => ({
      header: ['ID', 'Name', 'School', 'Term', 'Score', 'Grade', 'Change', 'Trend', 'Report Card'],
      rows: progressRows.map(({ beneficiary: b, latest, change, trend, reportCard }) => [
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
    period: currentTerm,
    build: () => ({
      header: ['ID', 'Name', 'School', 'Case Owner', 'Last Contact'],
      rows: missingReportCards.map(({ beneficiary: b }) => [b.id, b.name, b.school, b.caseOwner, b.lastContact]),
    }),
  },
  {
    id: 'RPT-04',
    name: 'Engagement log',
    description: 'Every recorded visit, call and mentorship session, newest first.',
    area: 'Engagement',
    period: asOf,
    build: () => ({
      header: ['Date', 'Type', 'Beneficiary ID', 'Beneficiary', 'Staff', 'Summary'],
      rows: engagementRows.map((e) => [e.date, e.type, e.beneficiary.id, e.beneficiary.name, e.staff, e.summary]),
    }),
  },
  {
    id: 'RPT-05',
    name: 'Volunteer caseload',
    description: 'Each volunteer with role, status, caseload and last engagement.',
    area: 'Volunteers',
    period: asOf,
    build: () => ({
      header: ['ID', 'Name', 'Role', 'County', 'Status', 'Caseload', 'Last Engagement'],
      rows: volunteerRows().map((v) => [v.id, v.name, v.roles.join(', '), v.county, v.status, v.caseload, v.lastEngagement]),
    }),
  },
  {
    id: 'RPT-06',
    name: 'School enrolment',
    description: 'Partner schools with beneficiaries enrolled, average score and report cards received.',
    area: 'Schools',
    period: currentTerm,
    build: () => ({
      header: ['ID', 'School', 'County', 'Category', 'Type', 'Enrolled', 'Average Score', 'Report Cards Received'],
      rows: schoolRows.map((s) => [s.id, s.name, s.county, s.category, s.type, s.enrolled, s.averageScore, s.reportCardsReceived]),
    }),
  },
]

const toReportRow = ({ build, ...report }: ReportDefinition): ReportRow => ({ ...report, records: build().rows.length })

const fileNameFor = (report: ReportDefinition) =>
  `${report.name.toLowerCase().replace(/[^a-z0-9]+/g, '-')}-${asOfDate}.csv`

export async function fetchReportSummary(): Promise<ReportSummary> {
  return {
    total: definitions.length,
    areas: new Set(definitions.map((d) => d.area)).size,
    beneficiaries: currentBeneficiaries().length,
    engagements: engagementRows.length,
    reportCardsMissing: missingReportCards.length,
  }
}

export async function fetchReports(query: ReportQuery): Promise<Page<ReportRow>> {
  const term = query.search.trim().toLowerCase()
  const matches = definitions.filter(
    (d) =>
      (query.area === 'all' || d.area === query.area) &&
      (!term || d.name.toLowerCase().includes(term) || d.description.toLowerCase().includes(term)),
  )
  const start = (query.page - 1) * query.pageSize
  return { rows: matches.slice(start, start + query.pageSize).map(toReportRow), total: matches.length }
}

export async function fetchReportFile(id: string): Promise<ReportFile | null> {
  const report = definitions.find((d) => d.id === id)
  return report ? { fileName: fileNameFor(report), csv: toCsv(report.build()) } : null
}
