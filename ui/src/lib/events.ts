import type { Page } from './beneficiaryList'
import { formatDate, partsOfIso, undatedThenNewest } from './dates'
import { activeEvents, eventStore, isMission, type EventEntry, type StoredEvent } from './eventStore'
import { queueMessage } from './messages'
import { label } from './missions'
import { ConflictError, type Draft } from './mockStore'
import { UserFacingError } from './errors'
import { eventContext, eventIsReadable, organizationContext } from './authContext'
import { assertAllowed, canAccessSection } from './permissions'
import { signedInUser } from './session'
import { applySort, type SortState, type SortValue } from './sort'
import { currentMembers, teamMemberStore } from './teamMembers'
import { budgetFootprint, budgetLineStore, financialRecordStore, removeBudgetOfDeletedEvent } from './eventBudgets'
import { allocationFootprint, allocationsOf, allocationStore, removeAllocationsOfDeletedEvent } from './missionAllocations'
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

const toRoot = (e: EventEntry): Root =>
  isMission(e)
    ? { event: missionRoot(e), href: `/missions/${encodeURIComponent(e.id)}`, childEvents: e.schoolVisits.length + (e.retreat.length ? 1 : 0) }
    : { event: e, href: `/events/${encodeURIComponent(e.id)}`, childEvents: 0 }

const roots = (archived = false): Root[] =>
  (archived ? eventStore.list().filter((e) => Boolean(e.archivedAt)) : activeEvents()).map(toRoot)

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
  archived?: boolean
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
  if (!canAccessSection(signedInUser, 'Events')) {
    return { rows: [], total: 0, engagedGraduates: 0, undated: 0 }
  }
  await Promise.all([eventStore.refresh(), teamMemberStore.refresh()])
  const term = query.search.trim().toLowerCase()
  const matches = roots(Boolean(query.archived))
    .filter(
      ({ event: e }) =>
        eventIsReadable(e.id) &&
        (query.type === 'all' || e.type === query.type) &&
        (query.phase === 'all' || e.phase === query.phase) &&
        (!term || e.title.toLowerCase().includes(term) || (e.edition ?? '').toLowerCase().includes(term)),
    )
    .sort(byDate)
  const ordered = applySort(matches, query.sort, eventSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return {
    rows: ordered.slice(start, start + pageSize).map(toRow),
    total: matches.length,
    engagedGraduates: new Set(matches.flatMap((r) => [...graduatesAttended(r.event.participants)])).size,
    undated: matches.filter((r) => !r.event.schedule.localDate).length,
  }
}

export async function fetchEvent(id: string): Promise<StoredEvent | null> {
  const trimmed = id.trim()
  if (!trimmed || !eventIsReadable(trimmed)) return null
  const [entry] = await Promise.all([eventStore.refreshOne(trimmed), teamMemberStore.refresh()])
  return entry && !isMission(entry) ? entry : null
}

export type StandaloneEventType = StoredEvent['type']
export const standaloneEventTypes: readonly StandaloneEventType[] = ['GND', 'GRADUATE_CHARITY', 'HARAMBEE', 'OTHER']

export type EventInput = Pick<StoredEvent, 'type' | 'title' | 'edition' | 'ownerId' | 'phase' | 'schedule' | 'venue'>

export const eventOwners = () => currentMembers().map((m) => ({ id: m.id, name: m.name }))

function assertScheduleValid(schedule?: EventSchedule) {
  if (schedule?.localDate && !partsOfIso(schedule.localDate)) {
    throw new UserFacingError('Enter a valid event date (YYYY-MM-DD).')
  }
}

export async function createEvent(input: EventInput) {
  assertAllowed(signedInUser, 'event.edit', organizationContext())
  const title = input.title.trim()
  if (!title) throw new UserFacingError('Enter a title for the event.')
  assertScheduleValid(input.schedule)
  const draft: Draft<StoredEvent> = {
    ...input,
    title,
    edition: input.edition?.trim() || null,
    venue: input.venue?.trim() || null,
    actualDate: null,
    outcome: null,
    participants: [],
  }
  return eventStore.createAsync(draft as Draft<EventEntry>)
}

export async function updateEvent(id: string, version: number, changes: Partial<EventInput>) {
  assertAllowed(signedInUser, 'event.edit', eventContext(id))
  const current = await eventStore.refreshOne(id)
  if (!current || current.version !== version) throw new ConflictError(current)
  if (current.archivedAt) throw new UserFacingError('Restore this event before editing it.')
  if (changes.title !== undefined && !changes.title.trim()) throw new UserFacingError('Enter a title for the event.')
  if (changes.phase !== undefined && changes.phase !== current.phase) {
    if (current.phase === 'COMPLETED') {
      throw new UserFacingError('A completed event cannot change phase.')
    }
    if (current.phase === 'CANCELLED' && (changes.phase === 'IN_PROGRESS' || changes.phase === 'COMPLETED')) {
      throw new UserFacingError('Move a cancelled event back to Draft or Planned before running or completing it.')
    }
  }
  assertScheduleValid(changes.schedule)
  const normalized: Partial<EventInput> = {
    ...changes,
    ...(changes.title !== undefined ? { title: changes.title.trim() } : {}),
    ...(changes.edition !== undefined ? { edition: changes.edition?.trim() || null } : {}),
    ...(changes.venue !== undefined ? { venue: changes.venue?.trim() || null } : {}),
  }
  const updated = await eventStore.updateAsync(id, version, normalized)
  if (!isMission(updated)) {
    const recipients = new Set<string>([
      ...(updated.ownerId ? [updated.ownerId] : []),
      ...updated.participants.map((p) => p.memberId),
    ])
    for (const recipientId of recipients) {
      try {
        await queueMessage(recipientId, 'event_updated', updated.id)
      } catch {
        // Best-effort notification: the event update has already committed.
      }
    }
  }
  return updated
}

export async function archiveEvent(id: string, version: number, reason: string) {
  assertAllowed(signedInUser, 'event.edit', eventContext(id))
  const cleanReason = reason.trim()
  if (!cleanReason) throw new UserFacingError('Give a reason for archiving this event.')
  return eventStore.archiveAsync(id, version, cleanReason)
}

export async function restoreEvent(id: string, version: number) {
  assertAllowed(signedInUser, 'event.edit', eventContext(id))
  return eventStore.restoreAsync(id, version)
}

export async function deleteEvent(id: string, version: number) {
  assertAllowed(signedInUser, 'event.delete', eventContext(id))
  const current = await eventStore.refreshOne(id)
  if (!current || current.version !== version) throw new ConflictError(current)
  if (!current.archivedAt) throw new UserFacingError('Archive this event before deleting it.')
  await allocationStore.refresh()
  if (allocationsOf(id).some((a) => a.payment)) throw new UserFacingError('Money was paid out on this event, so its records must stay.')
  await removeBudgetOfDeletedEvent(id)
  await removeAllocationsOfDeletedEvent(id)
  await eventStore.removeAsync(id, version)
}

const eventKeys = new Set(['events', 'event', 'event-footprint', 'finance', 'missions', 'mission', 'team', 'tasks', 'dashboard-summary', 'messages'])
export const isEventQuery = ({ queryKey }: { queryKey: readonly unknown[] }) => eventKeys.has(String(queryKey[0]))

export const eventFootprint = (id: string) => [budgetFootprint(id), allocationFootprint(id)].filter(Boolean).join(', plus ') || null

export async function fetchEventFootprint(id: string): Promise<string | null> {
  if (!eventIsReadable(id)) return null
  await Promise.all([budgetLineStore.refresh(), financialRecordStore.refresh(), allocationStore.refresh()])
  return eventFootprint(id)
}
