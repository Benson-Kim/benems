import type { Page } from './beneficiaryList'
import { formatDate, undatedThenNewest } from './dates'
import { activeEvents, eventStore, isMission, type EventEntry, type StoredEvent } from './eventStore'
import { label } from './missions'
import type { Draft } from './mockStore'
import { applySort, type SortState, type SortValue } from './sort'
import { currentMembers, teamMemberStore } from './teamMembers'
import { budgetFootprint, removeBudgetOfDeletedEvent } from './eventBudgets'
import { allocationFootprint, removeAllocationsOfDeletedEvent } from './missionAllocations'
import type { EventPhase, EventRecord, EventSchedule, EventType, MissionTrip, Participant } from './missionTypes'

export const rootEventTypes: readonly EventType[] = ['MISSION_TRIP', 'GND', 'GRADUATE_CHARITY', 'HARAMBEE', 'OTHER']

export const graduateOf = (memberId: string) => teamMemberStore.get(memberId)?.graduateId ?? null

export const graduatesAttended = (participants: readonly Participant[]) =>
  new Set(participants.flatMap((p) => (p.attendance === 'ATTENDED' ? (graduateOf(p.memberId) ?? []) : [])))

export function formatSchedule({ localDate, localTime, timezone }: EventSchedule) {
  if (!localDate) return null
  const when = localTime ? `${formatDate(localDate)}, ${localTime}` : formatDate(localDate)
  return `${when} (${timezone ?? 'timezone not confirmed'})`
}

const missionRoot = (t: MissionTrip): EventRecord => ({
  id: t.id,
  type: 'MISSION_TRIP',
  title: t.title,
  edition: t.cycleLabel,
  ownerId: t.usLiaisonId,
  phase: t.phase,
  schedule: { localDate: t.plannedArrival, localTime: null, timezone: 'Africa/Nairobi' },
  venue: t.venue,
  actualDate: null,
  outcome: null,
  edited: t.edited,
  participants: t.participants,
})

interface Root {
  event: EventRecord
  href: string
  childEvents: number
}

const roots = (): Root[] =>
  activeEvents().map((e) =>
    isMission(e)
      ? { event: missionRoot(e), href: `/missions/${e.id}`, childEvents: e.schoolVisits.length + (e.retreat.length ? 1 : 0) }
      : { event: e, href: `/events/${e.id}`, childEvents: 0 },
  )

export function eventLink(id: string) {
  const root = roots().find((r) => r.event.id === id)
  return root ? { title: root.event.title, href: root.href } : null
}

const byDate = (a: Root, b: Root) => undatedThenNewest(a.event.schedule.localDate, b.event.schedule.localDate)

export interface EventRow {
  id: string
  href: string
  type: EventType
  title: string
  edition: string | null
  schedule: EventSchedule
  phase: EventPhase
  childEvents: number
  participants: number
  rsvpConfirmed: number
  graduatesAttended: number
}

const toRow = ({ event: e, href, childEvents }: Root): EventRow => ({
  id: e.id,
  href,
  type: e.type,
  title: e.title,
  edition: e.edition,
  schedule: e.schedule,
  phase: e.phase,
  childEvents,
  participants: e.participants.length,
  rsvpConfirmed: e.participants.filter((p) => p.rsvp === 'CONFIRMED').length,
  graduatesAttended: graduatesAttended(e.participants).size,
})

export interface EventQuery {
  search: string
  type: EventType | 'all'
  phase: EventPhase | 'all'
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface EventPage extends Page<EventRow> {
  engagedGraduates: number
  undated: number
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const eventSortValues: Record<string, ((r: Root) => SortValue) | undefined> = {
  title: (r) => r.event.title,
  type: (r) => label(r.event.type),
  date: (r) => r.event.schedule.localDate,
  phase: (r) => label(r.event.phase),
  childEvents: (r) => r.childEvents,
  rsvpConfirmed: (r) => r.event.participants.filter((p) => p.rsvp === 'CONFIRMED').length,
  graduatesAttended: (r) => graduatesAttended(r.event.participants).size,
}

export async function fetchEvents(query: EventQuery): Promise<EventPage> {
  const term = query.search.trim().toLowerCase()
  const matches = roots()
    .filter(
      ({ event: e }) =>
        (query.type === 'all' || e.type === query.type) &&
        (query.phase === 'all' || e.phase === query.phase) &&
        (!term || e.title.toLowerCase().includes(term) || (e.edition ?? '').toLowerCase().includes(term)),
    )
    .sort(byDate)
  const ordered = applySort(matches, query.sort, eventSortValues)
  const start = (query.page - 1) * query.pageSize
  return {
    rows: ordered.slice(start, start + query.pageSize).map(toRow),
    total: matches.length,
    engagedGraduates: new Set(matches.flatMap((r) => [...graduatesAttended(r.event.participants)])).size,
    undated: matches.filter((r) => !r.event.schedule.localDate).length,
  }
}

export async function fetchEvent(id: string): Promise<StoredEvent | null> {
  const entry = eventStore.get(id)
  return entry && !isMission(entry) ? entry : null
}

export type StandaloneEventType = StoredEvent['type']
export const standaloneEventTypes: readonly StandaloneEventType[] = ['GND', 'GRADUATE_CHARITY', 'HARAMBEE', 'OTHER']

export type EventInput = Pick<StoredEvent, 'type' | 'title' | 'edition' | 'ownerId' | 'phase' | 'schedule' | 'venue'>

export const eventOwners = () => currentMembers().map((m) => ({ id: m.id, name: m.name }))

export async function createEvent(input: EventInput) {
  const draft: Draft<StoredEvent> = { ...input, actualDate: null, outcome: null, participants: [] }
  return eventStore.create(draft as Draft<EventEntry>)
}

export async function updateEvent(id: string, version: number, changes: Partial<EventInput>) {
  return eventStore.update(id, version, changes)
}

export async function archiveEvent(id: string, version: number, reason: string) {
  return eventStore.archive(id, version, reason)
}

export async function restoreEvent(id: string, version: number) {
  return eventStore.restore(id, version)
}

export async function deleteEvent(id: string, version: number) {
  eventStore.remove(id, version)
  removeBudgetOfDeletedEvent(id)
  removeAllocationsOfDeletedEvent(id)
}

const eventKeys = new Set(['events', 'event', 'missions', 'mission', 'team', 'dashboard'])
export const isEventQuery = ({ queryKey }: { queryKey: readonly unknown[] }) => eventKeys.has(String(queryKey[0]))

export const eventFootprint = (id: string) => [budgetFootprint(id), allocationFootprint(id)].filter(Boolean).join(', plus ') || null
