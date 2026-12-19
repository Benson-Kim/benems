import { trackedStatuses, type BeneficiaryStatus } from './beneficiaryStatus'
import { currentBeneficiaries, type BeneficiarySummary, type Page } from './beneficiaryList'
import { applySort, type SortState, type SortValue } from './sort'

export const asOfDate = '2025-04-25'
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
  thisMonth: number
  homeVisits: number
  schoolVisits: number
  noRecentContact: number
}

export interface BeneficiaryEngagement {
  rows: EngagementRow[]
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

const byId = new Map(currentBeneficiaries().map((b) => [b.id, b]))

export const engagementRows: readonly EngagementRow[] = log
  .flatMap(({ beneficiaryId, ...entry }) => {
    const beneficiary = byId.get(beneficiaryId)
    return beneficiary ? [{ ...entry, beneficiary }] : []
  })
  .sort((a, b) => b.date.localeCompare(a.date))

export const engagementStaff = [...new Set(engagementRows.map((r) => r.staff))].sort()

function latestDateBy(key: (row: EngagementRow) => string) {
  const latest = new Map<string, string>()
  for (const row of engagementRows) if (!latest.has(key(row))) latest.set(key(row), row.date)
  return latest
}

export const lastEngagementByStaff: ReadonlyMap<string, string> = latestDateBy((r) => r.staff)

const monthFormat = new Intl.DateTimeFormat('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })

export const asOfMonth = monthFormat.format(new Date(asOfDate))

function daysBetween(fromIso: string, toIso: string) {
  return Math.floor((Date.parse(toIso) - Date.parse(fromIso)) / dayMs)
}

function isContactOverdue(status: BeneficiaryStatus, latest: string | undefined) {
  if (!trackedStatuses.includes(status)) return false
  return latest === undefined || daysBetween(latest, asOfDate) > contactWindowDays
}

export async function fetchEngagementSummary(): Promise<EngagementSummary> {
  const monthPrefix = asOfDate.slice(0, 7)
  const thisMonth = engagementRows.filter((r) => r.date.startsWith(monthPrefix))
  const latestContact = latestDateBy((r) => r.beneficiary.id)
  const noRecentContact = currentBeneficiaries().filter((b) => isContactOverdue(b.status, latestContact.get(b.id))).length
  return {
    thisMonth: thisMonth.length,
    homeVisits: thisMonth.filter((r) => r.type === 'Home Visit').length,
    schoolVisits: thisMonth.filter((r) => r.type === 'School Visit').length,
    noRecentContact,
  }
}

export async function fetchBeneficiaryEngagement(beneficiary: BeneficiarySummary): Promise<BeneficiaryEngagement> {
  const rows = engagementRows.filter((r) => r.beneficiary.id === beneficiary.id)
  const latest = rows[0]?.date
  return {
    rows,
    daysSinceContact: latest === undefined ? null : daysBetween(latest, asOfDate),
    overdue: isContactOverdue(beneficiary.status, latest),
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
  const term = query.search.trim().toLowerCase()
  const matches = engagementRows.filter(
    (r) =>
      (query.type === 'all' || r.type === query.type) &&
      (query.staff === 'all' || r.staff === query.staff) &&
      (!term || r.beneficiary.name.toLowerCase().includes(term) || r.beneficiary.id.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, engagementSortValues)
  const start = (query.page - 1) * query.pageSize
  return { rows: ordered.slice(start, start + query.pageSize), total: matches.length }
}
