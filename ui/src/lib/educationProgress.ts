import { refreshAllStores } from './mockStore'
import { assertCanReadVia, canReadRecordAt, readableRows, type ReadSection } from './authContext'
import { trackedStatuses } from './beneficiaryStatus'
import { currentBeneficiaries, type BeneficiarySummary, type Page } from './beneficiaryList'
import { getStoredEducationBucket } from './educationStore'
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
  const seed: ResultSeed | undefined = results[beneficiary.id]
  const bucket = getStoredEducationBucket(beneficiary.id)
  let latest: TermResult | null = seed?.latest ?? null
  let previousScore: number | undefined = seed?.previousScore
  let hasUploadedCard = false

  if (bucket && bucket.records.length > 0) {
    // Only apply stored records if the user actually modified or uploaded documents for this beneficiary
    const docs = Object.values(bucket.documentsByRecord).flat()
    hasUploadedCard = docs.some(
      (d) =>
        d.id.startsWith('rc-') ||
        d.id.startsWith('ed-') ||
        d.id.startsWith('eddoc-') ||
        d.category === 'Report Card',
    )
    const history = Object.values(bucket.historyByRecord).flat()
    const edited = history.some((h) => h.id.startsWith('hist-'))
    if (edited || hasUploadedCard) {
      const top = bucket.records[0]
      const scoreMatch = top.averageGrade.match(/(\d+(?:\.\d+)?)\s*%/) ?? top.averageGrade.match(/\b(\d+(?:\.\d+)?)\b/)
      const parsedScore = scoreMatch ? Number.parseFloat(scoreMatch[1]) : Number.NaN
      const termLabel = `${top.academicYear} ${top.term}`
      const gradeToken = top.averageGrade.split(' ')[0] || top.gradeLabel
      if (!Number.isNaN(parsedScore) && parsedScore >= 0 && parsedScore <= 100) {
        if (seed && termLabel !== seed.latest.term) {
          previousScore = seed.latest.score
        }
        latest = { term: termLabel, score: Math.round(parsedScore), grade: gradeToken }
      } else if (hasUploadedCard) {
        latest = latest ?? { term: termLabel || currentTerm, score: 0, grade: gradeToken }
      }
    }
  }

  const change = previousScore === undefined || !latest ? null : latest.score - previousScore
  return {
    beneficiary,
    latest,
    change,
    trend: change === null ? null : trendFor(change),
    reportCard: latest?.term === currentTerm || hasUploadedCard ? 'Received' : 'Missing',
  }
}

/**
 * Tracked secondary students readable through one of `via`, narrowed to the actor's school scope.
 * Schools and Reports pass their own section so their pages read the rows their role allows.
 */
export function getProgressRows(via: readonly ReadSection[] = ['Education']): EducationProgressRow[] {
  const tracked = currentBeneficiaries().filter((b) => b.stage === 'Secondary student' && trackedStatuses.includes(b.status))
  return readableRows(via, tracked, (b) => b.school).map(toProgressRow)
}

export const currentTermScores = (rows: readonly EducationProgressRow[]) =>
  rows.flatMap((r) => (r.reportCard === 'Received' && r.latest ? [r.latest.score] : []))

export function getEducationSchools(): string[] {
  return [...new Set(getProgressRows().map((r) => r.beneficiary.school))].sort()
}

export async function fetchEducationSummary(): Promise<EducationSummary> {
  assertCanReadVia(['Education'])
  await refreshAllStores()
  const rows = getProgressRows()
  return {
    tracked: rows.length,
    reportCardsReceived: rows.filter((r) => r.reportCard === 'Received').length,
    reportCardsMissing: rows.filter((r) => r.reportCard === 'Missing').length,
    declining: rows.filter((r) => r.trend === 'Declining').length,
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
  assertCanReadVia(['Education'])
  await refreshAllStores()
  const term = query.search.trim().toLowerCase()
  const matches = getProgressRows().filter(
    ({ beneficiary: b, trend, reportCard }) =>
      (query.school === 'all' || b.school === query.school) &&
      (query.trend === 'all' || trend === query.trend) &&
      (query.reportCard === 'all' || reportCard === query.reportCard) &&
      (!term || b.name.toLowerCase().includes(term) || b.id.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, progressSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}

/** Null without education access to this beneficiary's school: the overview hides the progress card. */
export async function fetchBeneficiaryProgress(beneficiary: BeneficiarySummary): Promise<EducationProgressRow | null> {
  if (!canReadRecordAt(['Education'], beneficiary.school)) return null
  await refreshAllStores()
  return beneficiary.stage === 'Secondary student' && trackedStatuses.includes(beneficiary.status)
    ? toProgressRow(beneficiary)
    : null
}
