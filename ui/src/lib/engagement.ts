import { refreshAllStores } from './mockStore'
import { assertCanReadVia, canReadRecordAt, readableRows } from './authContext'
import { trackedStatuses, type BeneficiaryStatus } from './beneficiaryStatus'
import { currentBeneficiaries, lastContactIso, type BeneficiarySummary, type Page } from './beneficiaryList'
import { orgTodayIso } from './dates'
import { UserFacingError } from './errors'
import { applySort, type SortState, type SortValue } from './sort'
import { listAllContactLogs, listContactLogs } from './beneficiaryProfileStore'

export const contactWindowDays = 30

export const engagementTypes = ['Home Visit', 'School Visit', 'Phone Call', 'Mentorship Session'] as const
export type EngagementType = (typeof engagementTypes)[number]

export interface EngagementRow {
  id: string
  date: string
  type: EngagementType
  staff: string
  summary: string
  beneficiary: BeneficiarySummary
  successful?: boolean
}

export interface EngagementQuery {
  search: string
  type: EngagementType | 'all'
  staff: string
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface EngagementSummary {
  /** The day the figures were counted; the monthly ones cover its month so far. */
  asOf: string
  /** Date of the newest engagement on record, or null when there is none. */
  newest: string | null
  thisMonth: number
  homeVisits: number
  schoolVisits: number
  noRecentContact: number
}

export interface BeneficiaryEngagement {
  rows: EngagementRow[]
  lastContact: string | null
  daysSinceContact: number | null
  overdue: boolean
}

interface EngagementSeed {
  id: string
  beneficiaryId: string
  date: string
  type: EngagementType
  staff: string
  summary: string
}

const dayMs = 24 * 60 * 60 * 1000

const log: readonly EngagementSeed[] = [
  { id: 'eng-01', beneficiaryId: 'BEN-2025-000124', date: '2025-04-22', type: 'Phone Call', staff: 'Daniel Otieno', summary: 'Discussed the drop in maths; agreed weekly tutoring.' },
  { id: 'eng-02', beneficiaryId: 'BEN-2025-000158', date: '2025-04-21', type: 'Home Visit', staff: 'Samuel Kiptoo', summary: 'Met mother and grandmother; household stable, new uniform needed.' },
  { id: 'eng-03', beneficiaryId: 'BEN-2024-000110', date: '2025-04-19', type: 'School Visit', staff: 'Samuel Kiptoo', summary: 'Collected fees receipt; class teacher reports good attendance.' },
  { id: 'eng-04', beneficiaryId: 'BEN-2025-000123', date: '2025-04-18', type: 'School Visit', staff: 'Grace Wanjiku', summary: 'Teacher observation recorded; on track for Term 2.' },
  { id: 'eng-05', beneficiaryId: 'BEN-2024-000115', date: '2025-04-17', type: 'Mentorship Session', staff: 'Grace Wanjiku', summary: 'Career talk on technical and vocational courses.' },
  { id: 'eng-06', beneficiaryId: 'BEN-2024-000087', date: '2025-04-15', type: 'Phone Call', staff: 'Esther Mwangi', summary: 'KCSE revision plan agreed with guardian.' },
  { id: 'eng-07', beneficiaryId: 'BEN-2024-000101', date: '2025-04-11', type: 'Home Visit', staff: 'Grace Wanjiku', summary: 'Father back at work; fees top-up no longer needed.' },
  { id: 'eng-08', beneficiaryId: 'BEN-2025-000140', date: '2025-04-05', type: 'Phone Call', staff: 'Samuel Kiptoo', summary: 'Placement letter expected from Bishop Lawi Imathiu Secondary School.' },
  { id: 'eng-09', beneficiaryId: 'BEN-2025-000152', date: '2025-04-01', type: 'Phone Call', staff: 'Daniel Otieno', summary: 'Guardian unreachable twice; message left with neighbour.' },
  { id: 'eng-10', beneficiaryId: 'BEN-2025-000158', date: '2025-03-30', type: 'Phone Call', staff: 'Samuel Kiptoo', summary: 'Settling in well at Kaaga Girls.' },
  { id: 'eng-11', beneficiaryId: 'BEN-2025-000124', date: '2025-03-14', type: 'School Visit', staff: 'Daniel Otieno', summary: 'Mid-term results reviewed with the class teacher.' },
  { id: 'eng-12', beneficiaryId: 'BEN-2024-000087', date: '2025-03-08', type: 'Mentorship Session', staff: 'Esther Mwangi', summary: 'Study skills group session.' },
  { id: 'eng-13', beneficiaryId: 'BEN-2025-000131', date: '2025-03-02', type: 'Home Visit', staff: 'Grace Wanjiku', summary: 'Absent from school for two weeks; status set to Needs Follow-up.' },
  { id: 'eng-14', beneficiaryId: 'BEN-2025-000123', date: '2025-02-20', type: 'Home Visit', staff: 'Grace Wanjiku', summary: 'Annual home visit; family details updated.' },
  { id: 'eng-15', beneficiaryId: 'BEN-2024-000092', date: '2025-01-28', type: 'School Visit', staff: 'Daniel Otieno', summary: 'Support paused pending a fees agreement with the school.' },
  { id: 'eng-16', beneficiaryId: 'BEN-2023-000052', date: '2025-02-20', type: 'Phone Call', staff: 'Samuel Kiptoo', summary: 'Transfer to a school nearer home confirmed with the guardian.' },
  { id: 'eng-17', beneficiaryId: 'BEN-2023-000045', date: '2024-12-10', type: 'Mentorship Session', staff: 'Esther Mwangi', summary: 'Exit session after KCSE; next steps for college applications.' },
  { id: 'eng-18', beneficiaryId: 'BEN-2022-000018', date: '2024-08-14', type: 'Home Visit', staff: 'Esther Mwangi', summary: 'Family moved away; no forwarding contact, record set to Inactive.' },
]

function seededEngagementRows(liveById: ReadonlyMap<string, BeneficiarySummary>): EngagementRow[] {
  return log.flatMap(({ beneficiaryId, ...entry }) => {
    const beneficiary = liveById.get(beneficiaryId)
    return beneficiary ? [{ ...entry, beneficiary }] : []
  })
}

function engagementRowsFor(beneficiaries: readonly BeneficiarySummary[]): EngagementRow[] {
  const liveById = new Map(beneficiaries.map((b) => [b.id, b]))
  const seeded = seededEngagementRows(liveById)
  const logged: EngagementRow[] = listAllContactLogs().flatMap(({ beneficiaryId, entry }) => {
    const beneficiary = liveById.get(beneficiaryId)
    if (!beneficiary) return []
    return [{
      id: entry.id,
      date: entry.date,
      type: entry.kind === 'visit' ? 'School Visit' : 'Phone Call',
      staff: entry.recordedBy,
      summary: `${entry.outcome}${entry.successful ? '' : ' (unsuccessful attempt)'}: ${entry.summary}`,
      beneficiary,
      successful: entry.successful,
    }]
  })
  return [...logged, ...seeded].sort((a, b) => b.date.localeCompare(a.date))
}

/** Engagements the actor may read: needs Beneficiaries access, narrowed to beneficiaries at schools in scope. */
export function allEngagementRows(): EngagementRow[] {
  return engagementRowsFor(readableRows(['Beneficiaries'], currentBeneficiaries(), (b) => b.school))
}

export function getEngagementStaff(): string[] {
  return [...new Set(allEngagementRows().map((r) => r.staff))].sort()
}

function latestDateBy(key: (row: EngagementRow) => string, rows: readonly EngagementRow[]) {
  const latest = new Map<string, string>()
  for (const row of rows) if (!latest.has(key(row))) latest.set(key(row), row.date)
  return latest
}

/** Staff name to latest engagement date for the volunteer list: carries no beneficiary data, so it reads every row. */
export function getLastEngagementByStaff(): ReadonlyMap<string, string> {
  return latestDateBy((r) => r.staff, engagementRowsFor(currentBeneficiaries()))
}


function daysBetween(fromIso: string, toIso: string) {
  const fromMs = Date.parse(fromIso)
  const toMs = Date.parse(toIso)
  if (Number.isNaN(fromMs) || Number.isNaN(toMs)) return Number.POSITIVE_INFINITY
  return Math.max(0, Math.floor((toMs - fromMs) / dayMs))
}

/** The record keeps its own last contact date, which can be newer than anything in the log. */
function latestContactOf(beneficiary: BeneficiarySummary, logged: string | undefined): string | undefined {
  const onRecord = lastContactIso(beneficiary)
  return onRecord && (logged === undefined || onRecord > logged) ? onRecord : logged
}

function isContactOverdue(status: BeneficiaryStatus, latest: string | undefined, today: string) {
  if (!trackedStatuses.includes(status)) return false
  return latest === undefined || daysBetween(latest, today) > contactWindowDays
}

export async function fetchEngagementSummary(): Promise<EngagementSummary> {
  assertCanReadVia(['Beneficiaries'])
  await refreshAllStores()
  const allRows = allEngagementRows()
  const asOf = orgTodayIso()
  const monthPrefix = asOf.slice(0, 7)
  const thisMonth = allRows.filter((r) => r.date.startsWith(monthPrefix))
  const successfulRows = allRows.filter((r) => r.successful !== false)
  const latestContact = latestDateBy((r) => r.beneficiary.id, successfulRows)
  const inScope = readableRows(['Beneficiaries'], currentBeneficiaries(), (b) => b.school)
  const noRecentContact = inScope.filter((b) => isContactOverdue(b.status, latestContactOf(b, latestContact.get(b.id)), asOf)).length
  return {
    asOf,
    newest: allRows.at(0)?.date ?? null,
    thisMonth: thisMonth.length,
    homeVisits: thisMonth.filter((r) => r.type === 'Home Visit').length,
    schoolVisits: thisMonth.filter((r) => r.type === 'School Visit').length,
    noRecentContact,
  }
}

export async function fetchBeneficiaryEngagement(beneficiary: BeneficiarySummary): Promise<BeneficiaryEngagement> {
  assertCanReadVia(['Beneficiaries'])
  if (!canReadRecordAt(['Beneficiaries'], beneficiary.school)) {
    throw new UserFacingError('Your access does not cover this record. If you need it, ask an access administrator.')
  }
  await refreshAllStores()
  const logged: EngagementRow[] = listContactLogs(beneficiary.id).map((entry) => ({
    id: entry.id,
    date: entry.date,
    type: entry.kind === 'visit' ? 'School Visit' : 'Phone Call',
    staff: entry.recordedBy,
    summary: `${entry.outcome}${entry.successful ? '' : ' (unsuccessful attempt)'}: ${entry.summary}`,
    beneficiary,
    successful: entry.successful,
  }))
  const seeded: EngagementRow[] = log
    .filter((entry) => entry.beneficiaryId === beneficiary.id)
    .map(({ id, date, type, staff, summary }) => ({ id, date, type, staff, summary, beneficiary }))
  const rows = [...logged, ...seeded].sort((a, b) => b.date.localeCompare(a.date))
  const today = orgTodayIso()
  const latest = latestContactOf(beneficiary, rows.find((r) => r.successful !== false)?.date)
  const days = latest === undefined ? null : daysBetween(latest, today)
  return {
    rows,
    lastContact: latest ?? null,
    daysSinceContact: days !== null && Number.isFinite(days) ? days : null,
    overdue: isContactOverdue(beneficiary.status, latest, today),
  }
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const engagementSortValues: Record<string, ((r: EngagementRow) => SortValue) | undefined> = {
  date: (r) => r.date,
  beneficiary: (r) => r.beneficiary.name,
  type: (r) => r.type,
  summary: (r) => r.summary,
}

export async function fetchEngagements(query: EngagementQuery): Promise<Page<EngagementRow>> {
  assertCanReadVia(['Beneficiaries'])
  await refreshAllStores()
  const term = query.search.trim().toLowerCase()
  const matches = allEngagementRows().filter(
    (r) =>
      (query.type === 'all' || r.type === query.type) &&
      (query.staff === 'all' || r.staff === query.staff) &&
      (!term || r.beneficiary.name.toLowerCase().includes(term) || r.beneficiary.id.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, engagementSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}
