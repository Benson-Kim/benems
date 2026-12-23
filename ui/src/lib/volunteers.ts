import { refreshAllStores } from './mockStore'
import { currentBeneficiaries, type Page } from './beneficiaryList'
import { localTodayIso } from './dates'
import { getLastEngagementByStaff } from './engagement'
import { mean } from './numbers'
import { canAccessSection } from './permissions'
import { signedInUser } from './session'
import { applySort, type SortState, type SortValue } from './sort'
import { initialsOf, statusOf, teamMemberStore, type VolunteerRole, type VolunteerStatus } from './teamMembers'

export { volunteerRoles, volunteerStatuses, type VolunteerRole, type VolunteerStatus } from './teamMembers'

export const volunteerStatusStyles: Record<VolunteerStatus, string> = {
  Active: 'bg-success/10 text-success',
  'On Leave': 'bg-warning/10 text-warning',
  Inactive: 'bg-surface-muted text-ink-soft',
}

export interface VolunteerRow {
  id: string
  version: number
  name: string
  initials: string
  roles: VolunteerRole[]
  county: string
  since: string | null
  status: VolunteerStatus
  caseload: number
  lastEngagement: string | null
}

export interface VolunteerQuery {
  search: string
  role: VolunteerRole | 'all'
  status: VolunteerStatus | 'all'
  archived: boolean
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface VolunteerSummary {
  total: number
  active: number
  caseOwners: number
  averageCaseload: number
  onLeave: number
}

/** Team staff read the roster; report readers need it for the volunteer caseload report. */
const canReadVolunteers = () => canAccessSection(signedInUser, 'Team') || canAccessSection(signedInUser, 'Reports')

export function volunteerRows(today = localTodayIso(), archived = false): VolunteerRow[] {
  if (!canReadVolunteers()) return []
  const lastByStaff = getLastEngagementByStaff()
  const caseloads = new Map<string, number>()
  for (const b of currentBeneficiaries()) caseloads.set(b.caseOwner, (caseloads.get(b.caseOwner) ?? 0) + 1)
  return teamMemberStore
    .list()
    .filter((m) => Boolean(m.archivedAt) === archived && m.roles.length > 0)
    .map((m) => ({
      id: m.id,
      version: m.version,
      name: m.name,
      initials: initialsOf(m.name),
      roles: m.roles,
      county: m.county ?? '',
      since: m.since,
      status: statusOf(m, today),
      caseload: caseloads.get(m.name) ?? 0,
      lastEngagement: lastByStaff.get(m.name) ?? null,
    }))
    .sort((a, b) => a.name.localeCompare(b.name))
}

export async function fetchVolunteerSummary(today = localTodayIso()): Promise<VolunteerSummary> {
  if (!canAccessSection(signedInUser, 'Team')) {
    return { total: 0, active: 0, caseOwners: 0, averageCaseload: 0, onLeave: 0 }
  }
  await refreshAllStores()
  const rows = volunteerRows(today)
  const active = rows.filter((v) => v.status === 'Active')
  const caseOwners = active.filter((v) => v.roles.includes('Case Owner'))
  return {
    total: rows.length,
    active: active.length,
    caseOwners: caseOwners.length,
    averageCaseload: mean(caseOwners.map((v) => v.caseload)) ?? 0,
    onLeave: rows.filter((v) => v.status === 'On Leave').length,
  }
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const volunteerSortValues: Record<string, ((v: VolunteerRow) => SortValue) | undefined> = {
  name: (v) => v.name,
  role: (v) => v.roles.join(', '),
  caseload: (v) => v.caseload,
  lastEngagement: (v) => v.lastEngagement,
  status: (v) => v.status,
}

export async function fetchVolunteers(query: VolunteerQuery, today = localTodayIso()): Promise<Page<VolunteerRow>> {
  if (!canAccessSection(signedInUser, 'Team')) return { rows: [], total: 0 }
  await refreshAllStores()
  const term = query.search.trim().toLowerCase()
  const matches = volunteerRows(today, query.archived).filter(
    (v) =>
      (query.role === 'all' || v.roles.includes(query.role)) &&
      (query.status === 'all' || v.status === query.status) &&
      (!term || v.name.toLowerCase().includes(term) || v.county.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, volunteerSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}
