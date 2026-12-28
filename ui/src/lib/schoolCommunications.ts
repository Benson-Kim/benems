import { refreshAllStores } from './mockStore'
import type { Page } from './beneficiaryList'
import type { CountItem } from './dashboard'
import { orgTodayIso } from './dates'
import { lookup } from './mockLookup'
import { canAccessSection } from './permissions'
import { getSchoolRows, type SchoolRow } from './schools'
import { signedInUser } from './session'
import { applySort, type SortState, type SortValue } from './sort'
import { memberName } from './teamMembers'

export const communicationStatuses = ['Open', 'Waiting', 'Closed'] as const
export type CommunicationStatus = (typeof communicationStatuses)[number]

export const communicationStatusStyles: Record<CommunicationStatus, string> = {
  Open: 'bg-action/10 text-action',
  Waiting: 'bg-warning/10 text-warning',
  Closed: 'bg-surface-muted text-ink-soft',
}

export const communicationKinds = ['Note', 'Sent mail'] as const
export type CommunicationKind = (typeof communicationKinds)[number]

export const communicationKindStyles: Record<CommunicationKind, string> = {
  Note: 'bg-surface-muted text-ink',
  'Sent mail': 'bg-success/10 text-success',
}

export interface FollowUp {
  action: string
  due: string | null
}

export interface SchoolCommunicationRow {
  id: string
  schoolId: string
  school: string
  county: string
  liaison: string
  kind: CommunicationKind
  on: string
  subject: string
  summary: string
  followUp: FollowUp | null
  status: CommunicationStatus
  author: string
  editedOn: string
  version: number
}

export interface CommunicationQuery {
  search: string
  status: CommunicationStatus | 'all'
  kind: CommunicationKind | 'all'
  liaison: string | 'all'
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface LiaisonScope {
  liaison: string
  schools: string[]
}

export interface CommunicationSummary {
  open: number
  waiting: number
  followUpsOverdue: number
  followUpsUndated: number
  unassignedSchools: string[]
  activeBySchool: CountItem[]
  activeTotal: number
  scopes: LiaisonScope[]
}

const assignedLiaison: ReadonlyMap<string, string> = new Map([
  ['SCH-001', 'VOL-009'],
  ['SCH-002', 'VOL-002'],
  ['SCH-003', 'VOL-003'],
  ['SCH-004', 'VOL-001'],
])

type CommunicationSeed = Omit<SchoolCommunicationRow, 'school' | 'county' | 'liaison' | 'author'> & { authorId: string }

const seeds: readonly CommunicationSeed[] = [
  { id: 'COM-011', schoolId: 'SCH-002', kind: 'Note', on: '2025-04-24', subject: 'Visit day logistics', summary: 'The principal asked how many visitors to expect and whether the board will address the assembly.', followUp: { action: 'Send the visitor count', due: '2025-04-29' }, status: 'Open', authorId: 'VOL-002', editedOn: '2025-04-24', version: 1 },
  { id: 'COM-001', schoolId: 'SCH-004', kind: 'Note', on: '2025-04-22', subject: 'Retreat permission letter', summary: 'Called the principal about the retreat permission letter. She will sign once the board itinerary arrives.', followUp: { action: 'Send the itinerary to the principal', due: '2025-04-28' }, status: 'Waiting', authorId: 'VOL-001', editedOn: '2025-04-23', version: 2 },
  { id: 'COM-002', schoolId: 'SCH-003', kind: 'Sent mail', on: '2025-04-18', subject: 'Mission trip visit date', summary: 'Emailed the deputy principal proposing 6 May for the board visit, with the visit plan attached.', followUp: { action: 'Confirm the visit date', due: '2025-04-23' }, status: 'Waiting', authorId: 'VOL-001', editedOn: '2025-04-18', version: 1 },
  { id: 'COM-003', schoolId: 'SCH-004', kind: 'Note', on: '2025-04-15', subject: 'Former students still in touch', summary: 'Met the careers teacher, who will say how many former KenyaHELP students the school still hears from. No names are recorded here.', followUp: { action: 'Collect the count from the careers teacher', due: null }, status: 'Open', authorId: 'VOL-002', editedOn: '2025-04-15', version: 1 },
  { id: 'COM-005', schoolId: 'SCH-003', kind: 'Note', on: '2025-04-08', subject: 'Hall for retreat Day 2', summary: 'The principal agreed in principle to lend the hall for Day 2 and needs the request in writing.', followUp: { action: 'Send the written request', due: '2025-04-20' }, status: 'Open', authorId: 'VOL-003', editedOn: '2025-04-09', version: 2 },
  { id: 'COM-004', schoolId: 'SCH-002', kind: 'Sent mail', on: '2025-04-10', subject: 'Thank-you for the school visit', summary: 'Sent thanks to the principal for hosting last term’s visit.', followUp: null, status: 'Closed', authorId: 'VOL-002', editedOn: '2025-04-10', version: 1 },
  { id: 'COM-006', schoolId: 'SCH-001', kind: 'Note', on: '2025-04-03', subject: 'New principal introduction', summary: 'Visited to meet the new principal, shared KenyaHELP’s background and left the liaison’s contact.', followUp: null, status: 'Closed', authorId: 'VOL-009', editedOn: '2025-04-03', version: 1 },
  { id: 'COM-007', schoolId: 'SCH-002', kind: 'Sent mail', on: '2025-03-28', subject: 'Mission trip visit request', summary: 'Emailed the visit request for the board’s May trip.', followUp: { action: 'Chase a reply', due: '2025-04-30' }, status: 'Waiting', authorId: 'VOL-009', editedOn: '2025-04-11', version: 3 },
  { id: 'COM-008', schoolId: 'SCH-004', kind: 'Note', on: '2025-03-20', subject: 'Term 2 opening date', summary: 'Confirmed the term 2 opening date by phone for retreat planning.', followUp: null, status: 'Closed', authorId: 'VOL-002', editedOn: '2025-03-20', version: 1 },
  { id: 'COM-009', schoolId: 'SCH-003', kind: 'Note', on: '2025-03-14', subject: 'Parents’ meeting clash', summary: 'The deputy principal flagged a parents’ meeting on the first proposed visit day, so a new date is needed.', followUp: null, status: 'Closed', authorId: 'VOL-001', editedOn: '2025-03-18', version: 2 },
  { id: 'COM-010', schoolId: 'SCH-003', kind: 'Sent mail', on: '2025-02-26', subject: 'Annual partnership letter', summary: 'Sent the 2025 partnership letter signed by the board chair.', followUp: null, status: 'Closed', authorId: 'VOL-003', editedOn: '2025-02-26', version: 1 },
]

export function getCommunicationRows(): SchoolCommunicationRow[] {
  if (!canAccessSection(signedInUser, 'Schools')) return []
  const schoolsById: ReadonlyMap<string, SchoolRow> = new Map(getSchoolRows().map((s) => [s.id, s]))
  return seeds
    .filter((seed) => schoolsById.has(seed.schoolId))
    .map(({ authorId, ...seed }) => {
      const school = lookup(schoolsById, seed.schoolId)
      return {
        ...seed,
        school: school.name,
        county: school.county,
        liaison: memberName(lookup(assignedLiaison, seed.schoolId)),
        author: memberName(authorId),
      }
    })
}

export function getLiaisonNames(): string[] {
  return [...new Set(getCommunicationRows().map((c) => c.liaison))].sort()
}

const isActive = (c: SchoolCommunicationRow) => c.status !== 'Closed'

export const isOverdue = (c: SchoolCommunicationRow) =>
  isActive(c) && c.followUp !== null && c.followUp.due !== null && c.followUp.due < orgTodayIso()

const emptySummary = (): CommunicationSummary => ({
  open: 0,
  waiting: 0,
  followUpsOverdue: 0,
  followUpsUndated: 0,
  unassignedSchools: [],
  activeBySchool: [],
  activeTotal: 0,
  scopes: [],
})

export async function fetchCommunicationSummary(): Promise<CommunicationSummary> {
  if (!canAccessSection(signedInUser, 'Schools')) return emptySummary()
  await refreshAllStores()
  const rows = getCommunicationRows()
  const schools = getSchoolRows()
  const active = rows.filter(isActive)
  const scopes = new Map<string, string[]>()
  for (const school of schools) {
    const liaisonId = assignedLiaison.get(school.id)
    if (liaisonId) scopes.set(liaisonId, [...(scopes.get(liaisonId) ?? []), school.name])
  }
  return {
    open: rows.filter((c) => c.status === 'Open').length,
    waiting: rows.filter((c) => c.status === 'Waiting').length,
    followUpsOverdue: rows.filter(isOverdue).length,
    followUpsUndated: active.filter((c) => c.followUp !== null && c.followUp.due === null).length,
    unassignedSchools: schools.filter((s) => !assignedLiaison.has(s.id)).map((s) => s.name),
    activeBySchool: schools
      .map((s) => ({ label: s.name, count: active.filter((c) => c.schoolId === s.id).length }))
      .filter((s) => s.count > 0)
      .sort((a, b) => b.count - a.count),
    activeTotal: active.length,
    scopes: [...scopes].map(([id, schoolList]) => ({ liaison: memberName(id), schools: schoolList })),
  }
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const communicationSortValues: Record<string, ((c: SchoolCommunicationRow) => SortValue) | undefined> = {
  date: (c) => c.on,
  school: (c) => c.school,
  subject: (c) => c.subject,
  kind: (c) => c.kind,
  followUp: (c) => c.followUp?.due,
  status: (c) => c.status,
  lastEdit: (c) => c.editedOn,
}

export async function fetchCommunications(query: CommunicationQuery): Promise<Page<SchoolCommunicationRow>> {
  if (!canAccessSection(signedInUser, 'Schools')) return { rows: [], total: 0 }
  await refreshAllStores()
  const term = query.search.trim().toLowerCase()
  const matches = getCommunicationRows()
    .filter(
      (c) =>
        (query.status === 'all' || c.status === query.status) &&
        (query.kind === 'all' || c.kind === query.kind) &&
        (query.liaison === 'all' || c.liaison === query.liaison) &&
        (!term || c.school.toLowerCase().includes(term) || c.subject.toLowerCase().includes(term)),
    )
    .sort((a, b) => b.on.localeCompare(a.on))
  const ordered = applySort(matches, query.sort, communicationSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}
