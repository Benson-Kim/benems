import { refreshAllStores } from './mockStore'
import { assertCanReadVia, readableRows, type ReadSection } from './authContext'
import { graduateBeneficiaries, type BeneficiarySummary, type Page } from './beneficiaryList'
import { asOfDate } from './engagement'
import { noGraduateDetails, type Enrolment, type EnrolmentState } from './graduateRecords'
import { lookup } from './mockLookup'
import { applySort, type SortState, type SortValue } from './sort'
import { memberName } from './teamMembers'

export { enrolmentStates, type Enrolment, type EnrolmentState } from './graduateRecords'

export const graduateStatuses = ['Active', 'Archived'] as const
export type GraduateStatus = (typeof graduateStatuses)[number]

export const graduateStatusStyles: Record<GraduateStatus, string> = {
  Active: 'bg-success/10 text-success',
  Archived: 'bg-surface-muted text-ink-soft',
}

export const enrolmentStateStyles: Record<EnrolmentState, string> = {
  Planned: 'bg-surface-muted text-ink',
  Active: 'bg-action/10 text-action',
  'On Hold': 'bg-warning/10 text-warning',
  Completed: 'bg-success/10 text-success',
  Withdrawn: 'bg-surface-muted text-ink-soft',
}

export const coverageWindows = [90, 180, 365] as const
export type CoverageWindow = (typeof coverageWindows)[number]

export interface GraduateRow {
  id: string
  name: string
  initials: string
  formerSchool: string
  kcseYear: number | null
  status: GraduateStatus
  enrolments: Enrolment[]
  followUp: { reason: string; owner: string } | null
  editor: string
  editedOn: string
  version: number
}

export interface GraduateQuery {
  search: string
  status: GraduateStatus | 'all'
  enrolment: EnrolmentState | 'all'
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface AcademicCoverage {
  covered: number
  enrolled: number
  unknown: number
  window: CoverageWindow
}

export interface GraduateSummary {
  graduates: number
  archived: number
  coverage: AcademicCoverage
  followUps: number
  notInStudy: number
}

function toGraduateRow(b: BeneficiarySummary): GraduateRow {
  const { kcseYear, enrolments, followUp, editorId, editedOn } = b.graduate ?? noGraduateDetails
  return {
    id: b.id,
    name: b.name,
    initials: b.initials,
    formerSchool: b.school,
    kcseYear,
    status: b.archivedAt ? 'Archived' : 'Active',
    enrolments: enrolments.map((e) => ({ ...e })),
    followUp: followUp && { reason: followUp.reason, owner: memberName(followUp.ownerId) },
    editor: editorId ? memberName(editorId) : '',
    editedOn: editedOn ?? '',
    version: b.version,
  }
}

const allGraduateRows = (): GraduateRow[] => graduateBeneficiaries().map(toGraduateRow)

/**
 * Graduates the signed-in actor may read through one of `via`, narrowed to their school scope.
 * Aggregate projections read through 'Reports'; record views through 'Beneficiaries'.
 */
export const graduateRows = (via: readonly ReadSection[] = ['Beneficiaries', 'Reports']): GraduateRow[] =>
  readableRows(via, allGraduateRows(), (g) => g.formerSchool)

/** Name lookup for modules that guard their own records (scholarship candidates). */
export const graduateById = (id: string) => lookup(new Map(allGraduateRows().map((g) => [g.id, g])), id)

export const isCurrent = (e: Enrolment) => e.state === 'Active' || e.state === 'On Hold'

export const currentEnrolments = (g: GraduateRow) => g.enrolments.filter(isCurrent)

export function latestUpdate(enrolments: readonly Enrolment[]): string | null {
  const known = enrolments.flatMap((e) => (e.lastUpdate ? [e.lastUpdate] : []))
  return known.length ? known.reduce((a, b) => (a > b ? a : b)) : null
}

export function windowStart(window: CoverageWindow): string {
  const start = new Date(`${asOfDate}T00:00:00Z`)
  start.setUTCDate(start.getUTCDate() - window)
  return start.toISOString().slice(0, 10)
}

export async function fetchGraduateSummary(window: CoverageWindow): Promise<GraduateSummary> {
  assertCanReadVia(['Beneficiaries'])
  await refreshAllStores()
  const all = graduateRows(['Beneficiaries'])
  const kept = all.filter((g) => g.status !== 'Archived')
  const enrolled = kept.filter((g) => currentEnrolments(g).length > 0)
  const updates = enrolled.map((g) => latestUpdate(currentEnrolments(g)))
  const since = windowStart(window)
  return {
    graduates: new Set(kept.map((g) => g.id)).size,
    archived: all.length - kept.length,
    coverage: {
      covered: updates.filter((u) => u !== null && u >= since).length,
      enrolled: enrolled.length,
      unknown: updates.filter((u) => u === null).length,
      window,
    },
    followUps: kept.filter((g) => g.followUp !== null).length,
    notInStudy: kept.length - enrolled.length,
  }
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const graduateSortValues: Record<string, ((g: GraduateRow) => SortValue) | undefined> = {
  name: (g) => g.name,
  formerSchool: (g) => g.formerSchool,
  followUp: (g) => g.followUp?.reason,
  status: (g) => g.status,
  lastEdit: (g) => g.editedOn,
}

export async function fetchGraduates(query: GraduateQuery): Promise<Page<GraduateRow>> {
  assertCanReadVia(['Beneficiaries'])
  await refreshAllStores()
  const term = query.search.trim().toLowerCase()
  const matches = graduateRows(['Beneficiaries']).filter(
    (g) =>
      (query.status === 'all' || g.status === query.status) &&
      (query.enrolment === 'all' || g.enrolments.some((e) => e.state === query.enrolment)) &&
      (!term || g.name.toLowerCase().includes(term) || g.id.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, graduateSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}
