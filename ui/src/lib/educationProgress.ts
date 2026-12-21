import { trackedStatuses } from './beneficiaryStatus'
import { currentBeneficiaries, type BeneficiarySummary, type Page } from './beneficiaryList'
import { applySort, type SortState, type SortValue } from './sort'

export const currentTerm = '2025 Term 1'

export const progressTrends = ['Improving', 'Steady', 'Declining'] as const
export type ProgressTrend = (typeof progressTrends)[number]

export const reportCardStates = ['Received', 'Missing'] as const
export type ReportCardState = (typeof reportCardStates)[number]

export interface TermResult {
  term: string
  score: number
  grade: string
}

export interface EducationProgressRow {
  beneficiary: BeneficiarySummary
  latest: TermResult | null
  change: number | null
  trend: ProgressTrend | null
  reportCard: ReportCardState
}

export interface EducationProgressQuery {
  search: string
  school: string
  trend: ProgressTrend | 'all'
  reportCard: ReportCardState | 'all'
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface EducationSummary {
  tracked: number
  reportCardsReceived: number
  reportCardsMissing: number
  declining: number
}

interface ResultSeed {
  latest: TermResult
  previousScore?: number
}

const trendThreshold = 2

const results: Readonly<Record<string, ResultSeed>> = {
  'BEN-2025-000123': { latest: { term: '2025 Term 1', score: 75, grade: 'B' }, previousScore: 72 },
  'BEN-2025-000124': { latest: { term: '2025 Term 1', score: 68, grade: 'C+' }, previousScore: 74 },
  'BEN-2024-000087': { latest: { term: '2025 Term 1', score: 81, grade: 'A-' }, previousScore: 80 },
  'BEN-2024-000092': { latest: { term: '2024 Term 3', score: 54, grade: 'D+' }, previousScore: 60 },
  'BEN-2024-000101': { latest: { term: '2025 Term 1', score: 71, grade: 'B-' }, previousScore: 66 },
  'BEN-2024-000110': { latest: { term: '2025 Term 1', score: 64, grade: 'C' }, previousScore: 65 },
  'BEN-2025-000152': { latest: { term: '2025 Term 1', score: 62, grade: 'C' } },
  'BEN-2024-000115': { latest: { term: '2024 Term 3', score: 69, grade: 'C+' }, previousScore: 70 },
  'BEN-2025-000158': { latest: { term: '2025 Term 1', score: 77, grade: 'B+' } },
}

function trendFor(change: number): ProgressTrend {
  if (change >= trendThreshold) return 'Improving'
  if (change <= -trendThreshold) return 'Declining'
  return 'Steady'
}

function toProgressRow(beneficiary: BeneficiarySummary): EducationProgressRow {
  const result: ResultSeed | undefined = results[beneficiary.id]
  const change = result?.previousScore === undefined ? null : result.latest.score - result.previousScore
  return {
    beneficiary,
    latest: result?.latest ?? null,
    change,
    trend: change === null ? null : trendFor(change),
    reportCard: result?.latest.term === currentTerm ? 'Received' : 'Missing',
  }
}

export const progressRows: readonly EducationProgressRow[] = currentBeneficiaries()
  .filter((b) => b.stage === 'Secondary student' && trackedStatuses.includes(b.status))
  .map(toProgressRow)

export const currentTermScores = (rows: readonly EducationProgressRow[]) =>
  rows.flatMap((r) => (r.reportCard === 'Received' && r.latest ? [r.latest.score] : []))

export const educationSchools = [...new Set(progressRows.map((r) => r.beneficiary.school))].sort()

export async function fetchEducationSummary(): Promise<EducationSummary> {
  return {
    tracked: progressRows.length,
    reportCardsReceived: progressRows.filter((r) => r.reportCard === 'Received').length,
    reportCardsMissing: progressRows.filter((r) => r.reportCard === 'Missing').length,
    declining: progressRows.filter((r) => r.trend === 'Declining').length,
  }
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const progressSortValues: Record<string, ((r: EducationProgressRow) => SortValue) | undefined> = {
  name: (r) => r.beneficiary.name,
  school: (r) => r.beneficiary.school,
  level: (r) => r.beneficiary.level,
  latest: (r) => r.latest?.term,
  score: (r) => r.latest?.score,
  change: (r) => r.change,
  reportCard: (r) => r.reportCard,
}

export async function fetchEducationProgress(query: EducationProgressQuery): Promise<Page<EducationProgressRow>> {
  const term = query.search.trim().toLowerCase()
  const matches = progressRows.filter(
    ({ beneficiary: b, trend, reportCard }) =>
      (query.school === 'all' || b.school === query.school) &&
      (query.trend === 'all' || trend === query.trend) &&
      (query.reportCard === 'all' || reportCard === query.reportCard) &&
      (!term || b.name.toLowerCase().includes(term) || b.id.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, progressSortValues)
  const start = (query.page - 1) * query.pageSize
  return { rows: ordered.slice(start, start + query.pageSize), total: matches.length }
}

export async function fetchBeneficiaryProgress(beneficiary: BeneficiarySummary): Promise<EducationProgressRow | null> {
  return trackedStatuses.includes(beneficiary.status) ? toProgressRow(beneficiary) : null
}
