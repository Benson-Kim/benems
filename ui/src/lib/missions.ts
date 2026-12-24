import type { Page } from './beneficiaryList'
import { eventStore, isMission, type EventEntry, type StoredMission } from './eventStore'
import { ConflictError, type Draft } from './mockStore'
import { UserFacingError } from './errors'
import { partsOfIso, undatedThenNewest } from './dates'
import { canReadVia, eventContext, eventIsReadable, organizationContext } from './authContext'
import { assertAllowed, can } from './permissions'
import { signedInUser } from './session'
import { applySort, type SortState, type SortValue } from './sort'
import type { ApprovalCategory, EventPhase, MissionTrip, PlanApproval, Readiness, RetreatDay, ScheduleChange, SchoolVisit } from './missionTypes'

const success = 'bg-success/10 text-success'
const warning = 'bg-warning/10 text-warning'
const danger = 'bg-danger/10 text-danger'
const neutral = 'bg-surface-muted text-ink-soft'

const labelOverrides: Record<string, string> = { GND: 'GND', US_BOARD: 'US board', PSS: 'PSS', TODO: 'To do' }

export const label = (code: string) =>
  Object.prototype.hasOwnProperty.call(labelOverrides, code)
    ? labelOverrides[code]
    : code.charAt(0) + code.slice(1).toLowerCase().replaceAll('_', ' ')

export const phaseTone: Record<EventPhase, string> = {
  DRAFT: neutral,
  PLANNED: neutral,
  CONFIRMED: success,
  IN_PROGRESS: warning,
  COMPLETED: success,
  CANCELLED: danger,
}

export const readinessTone: Record<Readiness, string> = { READY: success, REVIEW_REQUIRED: warning, BLOCKED: danger, CANCELLED: neutral }

export const toneFor = (code: string) =>
  ['CONFIRMED', 'ATTENDED', 'DONE', 'APPROVED', 'COMPLETED'].includes(code)
    ? success
    : ['DECLINED', 'ABSENT', 'BLOCKED', 'REJECTED', 'CANCELLED'].includes(code)
      ? danger
      : ['PENDING', 'INVITED', 'IN_PROGRESS', 'EXCUSED', 'SENT_BACK'].includes(code)
        ? warning
        : neutral

export { memberName } from './teamMembers'

export const approvalCategories: readonly ApprovalCategory[] = ['OPERATIONS', 'SCHOOL_PERMISSION', 'SAFEGUARDING']

export interface ApprovalStatus {
  category: ApprovalCategory
  current: PlanApproval | null
  stale: PlanApproval | null
}

export function approvalStatus(trip: MissionTrip): ApprovalStatus[] {
  const latest = (category: ApprovalCategory, current: boolean) =>
    trip.approvals
      .filter((a) => a.category === category && (a.revision === trip.programmeRevision) === current)
      .sort((a, b) => b.at.localeCompare(a.at))[0] ?? null
  return approvalCategories.map((category) => ({ category, current: latest(category, true), stale: latest(category, false) }))
}

export function missionReadiness(trip: MissionTrip): Readiness {
  if (trip.phase === 'CANCELLED') return 'CANCELLED'
  const outcomes = approvalStatus(trip).map((s) => s.current?.outcome)
  if (outcomes.includes('REJECTED')) return 'BLOCKED'
  return outcomes.every((o) => o === 'APPROVED') ? 'READY' : 'REVIEW_REQUIRED'
}

export const ratio = (part: number, whole: number) => (whole === 0 ? null : part / whole)

export function visitsDelivered(trip: MissionTrip) {
  const completed = trip.schoolVisits.filter((v) => v.phase === 'COMPLETED')
  return { visits: new Set(completed.map((v) => v.id)).size, schools: new Set(completed.map((v) => v.schoolName)).size }
}

export function studentDays(trip: MissionTrip) {
  const counts = trip.retreat.filter((d) => d.state !== 'CANCELLED').flatMap((d) => d.schoolCounts)
  const recorded = counts.flatMap((c) => (c.actual === null ? [] : [c.actual]))
  return {
    total: recorded.length ? recorded.reduce((sum, n) => sum + n, 0) : null,
    recorded: recorded.length,
    expected: counts.length,
  }
}

export function leaderCompletion(trip: MissionTrip) {
  const leaders = trip.participants.filter((p) => p.group === 'GRAD_LEADER').map((p) => p.memberId)
  const attendedOn = (id: string) => trip.retreat.filter((d) => d.attendance[id] === 'ATTENDED').length
  const anyDay = new Set(trip.retreat.flatMap((d) => Object.keys(d.attendance).filter((id) => d.attendance[id] === 'ATTENDED')))
  return {
    leaders: leaders.length,
    allThreeDays: leaders.filter((id) => attendedOn(id) === 3).length,
    anyDayAdults: anyDay.size,
  }
}

export interface MissionRow {
  id: string
  version: number
  title: string
  cycleLabel: string
  plannedArrival: string | null
  plannedDeparture: string | null
  phase: EventPhase
  readiness: Readiness
  schoolVisits: number
  team: number
}

export interface MissionQuery {
  search: string
  phase: EventPhase | 'all'
  archived: boolean
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const missionSortValues: Record<string, ((m: MissionRow) => SortValue) | undefined> = {
  title: (m) => m.title,
  arrival: (m) => m.plannedArrival,
  departure: (m) => m.plannedDeparture,
  phase: (m) => label(m.phase),
  readiness: (m) => label(m.readiness),
  schoolVisits: (m) => m.schoolVisits,
  team: (m) => m.team,
}

export const missionPhases: readonly EventPhase[] = ['DRAFT', 'PLANNED', 'CONFIRMED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED']

export async function fetchMissions(query: MissionQuery): Promise<Page<MissionRow>> {
  if (!canReadVia(['Events'])) return { rows: [], total: 0 }
  await eventStore.refresh()
  const term = query.search.trim().toLowerCase()
  const matches = eventStore
    .list()
    .filter(isMission)
    .filter(
      (t) =>
        eventIsReadable(t.id) &&
        Boolean(t.archivedAt) === query.archived &&
        (query.phase === 'all' || t.phase === query.phase) &&
        (!term || t.title.toLowerCase().includes(term) || t.cycleLabel.toLowerCase().includes(term)),
    )
    .sort((a, b) => undatedThenNewest(a.plannedArrival, b.plannedArrival))
    .map((t) => ({
      id: t.id,
      version: t.version,
      title: t.title,
      cycleLabel: t.cycleLabel,
      plannedArrival: t.plannedArrival,
      plannedDeparture: t.plannedDeparture,
      phase: t.phase,
      readiness: missionReadiness(t),
      schoolVisits: t.schoolVisits.length,
      team: t.participants.length,
    }))
  const ordered = applySort(matches, query.sort, missionSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}

export async function fetchMission(id: string): Promise<StoredMission | null> {
  const trimmed = id.trim()
  if (!trimmed || !eventIsReadable(trimmed)) return null
  const entry = await eventStore.refreshOne(trimmed)
  return entry && isMission(entry) ? entry : null
}

export type MissionInput = Pick<
  MissionTrip,
  'title' | 'occurrenceCode' | 'cycleLabel' | 'plannedArrival' | 'plannedDeparture' | 'usLiaisonId' | 'kenyaCoordinatorId' | 'phase' | 'venue'
>

const programmeFields = ['plannedArrival', 'plannedDeparture', 'venue'] as const

const codeTaken = (code: string, exceptId?: string) =>
  eventStore.list().some((e) => isMission(e) && e.id !== exceptId && e.occurrenceCode.toLowerCase() === code.toLowerCase())

const yearOf = (text: string) => text.match(/\d{4}/)?.[0] ?? null

const cycleTaken = (year: string, exceptId?: string) =>
  eventStore.list().some((e) => isMission(e) && e.id !== exceptId && yearOf(e.cycleLabel) === year)

function cycleProblem(input: MissionInput, exceptId?: string): string | null {
  const year = yearOf(input.cycleLabel)
  if (!year) return 'Give the cycle its year, for example 2028 cycle.'
  if (cycleTaken(year, exceptId)) return `Another mission trip already covers the ${year} cycle. There is one trip per year.`
  const codeYear = yearOf(input.occurrenceCode)
  if (codeYear && codeYear !== year) return `The occurrence code ${input.occurrenceCode} names ${codeYear}, but the cycle is ${year}.`
  if (input.plannedArrival && yearOf(input.plannedArrival) !== year) return `The arrival date must fall in ${year}, the year of the cycle.`
  return null
}

export function missionProblem(input: MissionInput, exceptId?: string): string | null {
  const title = input.title.trim()
  const occurrenceCode = input.occurrenceCode.trim()
  const cycleLabel = input.cycleLabel.trim()
  const venue = input.venue.trim()
  if (!title) return 'Enter a title for the mission trip.'
  if (!occurrenceCode) return 'Enter an occurrence code, for example MT-2028.'
  if (codeTaken(occurrenceCode, exceptId)) return `Another mission trip already uses ${occurrenceCode}.`
  if (!cycleLabel) return 'Enter the cycle, for example 2028 cycle.'
  const cycle = cycleProblem({ ...input, title, occurrenceCode, cycleLabel, venue }, exceptId)
  if (cycle) return cycle
  if (!venue) return 'Enter the base for the trip.'
  if (!input.usLiaisonId) return 'Choose a US liaison.'
  if (!input.kenyaCoordinatorId) return 'Choose a Kenya coordinator.'
  if (input.plannedArrival && !isIsoDate(input.plannedArrival)) return 'Enter a valid arrival date (YYYY-MM-DD).'
  if (input.plannedDeparture && !isIsoDate(input.plannedDeparture)) return 'Enter a valid departure date (YYYY-MM-DD).'
  if (input.plannedArrival && input.plannedDeparture && input.plannedDeparture < input.plannedArrival)
    return 'The departure date cannot be before the arrival date.'
  return phaseProblem(input, exceptId)
}

const approvalGatedPhases: readonly EventPhase[] = ['CONFIRMED', 'IN_PROGRESS', 'COMPLETED']

function phaseProblem(input: MissionInput, exceptId?: string): string | null {
  const stored = exceptId ? eventStore.get(exceptId) : null
  const trip = stored && isMission(stored) ? stored : null
  if (trip && trip.phase !== input.phase) {
    if (trip.phase === 'COMPLETED') return 'A completed mission trip cannot change phase.'
    if (trip.phase === 'CANCELLED' && approvalGatedPhases.includes(input.phase)) {
      return 'Move a cancelled mission trip back to Draft or Planned before confirming or running it.'
    }
  }
  if (!approvalGatedPhases.includes(input.phase) || trip?.phase === input.phase) return null
  const retreat = trip ? retreatProblem({ ...trip, ...input }) : 'The retreat needs exactly days 1, 2 and 3.'
  if (retreat) return `The trip cannot be marked ${label(input.phase)} yet. ${retreat}`
  const revision = trip ? trip.programmeRevision + (startsNewRevision(trip, input) ? 1 : 0) : 1
  const approved = (trip ? approvalStatus({ ...trip, programmeRevision: revision }) : [])
    .filter((s) => s.current?.outcome === 'APPROVED')
    .map((s) => s.category)
  const needed = approvalCategories.filter((c) => !approved.includes(c)).map(label)
  if (!needed.length) return null
  return `The trip cannot be marked ${label(input.phase)} until plan revision ${revision} is approved for: ${needed.join(', ')}. A completed task does not count as an approval.`
}

const assertValid = (input: MissionInput, exceptId?: string) => {
  const problem = missionProblem(input, exceptId)
  if (problem) throw new UserFacingError(problem)
}

const cancels = (trip: MissionTrip, input: MissionInput) => trip.phase !== 'CANCELLED' && input.phase === 'CANCELLED'

export const startsNewRevision = (trip: MissionTrip, input: MissionInput) =>
  cancels(trip, input) || programmeFields.some((field) => trip[field] !== input[field])

const isIsoDate = (text: string) => partsOfIso(text) !== null

const addDays = (date: string, days: number) => {
  if (!isIsoDate(date) || !Number.isFinite(days)) return date
  const d = new Date(`${date}T00:00:00Z`)
  if (Number.isNaN(d.getTime())) return date
  d.setUTCDate(d.getUTCDate() + Math.trunc(days))
  if (Number.isNaN(d.getTime())) return date
  return d.toISOString().slice(0, 10)
}

const daysBetween = (from: string, to: string) => Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000)

const shift = (stamp: string | null, days: number) =>
  stamp && isIsoDate(stamp.slice(0, 10)) ? addDays(stamp.slice(0, 10), days) + stamp.slice(10) : stamp

const change = (subject: string, from: string | null, to: string | null): ScheduleChange => ({
  at: new Date().toISOString(),
  subject,
  from,
  to,
})

const fieldSubjects = { plannedArrival: 'Trip arrival', plannedDeparture: 'Trip departure', venue: 'Trip base' } as const

function tripChanges(trip: MissionTrip, input: MissionInput): ScheduleChange[] {
  const moved = programmeFields.filter((f) => trip[f] !== input[f]).map((f) => change(fieldSubjects[f], trip[f], input[f]))
  return cancels(trip, input) ? [...moved, change('Trip cancelled', trip.phase, 'CANCELLED')] : moved
}

function storedTrip(id: string, version?: number) {
  const trip = eventStore.get(id)
  if (!trip || !isMission(trip)) {
    if (version !== undefined) throw new ConflictError(null)
    throw new UserFacingError('This mission trip no longer exists.')
  }
  if (version !== undefined && trip.version !== version) throw new ConflictError(trip)
  if (trip.archivedAt) throw new UserFacingError('This mission trip is archived. Restore it before changing it.')
  return trip
}

const outsideTrip = (trip: MissionTrip, date: string) =>
  yearOf(date) !== yearOf(trip.cycleLabel) ||
  Boolean((trip.plannedArrival && date < trip.plannedArrival) || (trip.plannedDeparture && date > trip.plannedDeparture))

const outsideMessage = (what: string) => `${what} must fall in the trip's cycle year, between its arrival and departure.`

function retreatDatesProblem(trip: MissionTrip): string | null {
  const days = [...trip.retreat].sort((a, b) => a.dayNumber - b.dayNumber)
  if (days.map((d) => d.dayNumber).join() !== '1,2,3') return 'The retreat needs exactly days 1, 2 and 3.'
  const first = days[0].localDate
  if (!first || days.some((d, i) => !d.localDate || daysBetween(first, d.localDate) !== i))
    return 'The three retreat days need consecutive dates.'
  return days.some((d) => d.localDate && outsideTrip(trip, d.localDate)) ? outsideMessage('The retreat') : null
}

export function retreatProblem(trip: MissionTrip): string | null {
  const dates = retreatDatesProblem(trip)
  if (dates) return dates
  const bare = trip.retreat.find((d) => d.state !== 'CANCELLED' && !d.sessions.length)
  return bare ? `Retreat day ${bare.dayNumber} has no sessions yet.` : null
}

async function rescheduled(trip: StoredMission, version: number, changes: Partial<Draft<StoredMission>>, history: ScheduleChange[]) {
  const next: Partial<Draft<StoredMission>> = {
    ...changes,
    programmeRevision: trip.programmeRevision + 1,
    scheduleHistory: [...(trip.scheduleHistory ?? []), ...history],
  }
  return (await eventStore.updateAsync(trip.id, version, next as Partial<Draft<EventEntry>>)) as StoredMission
}

const settled = (state: string) => state === 'COMPLETED' || state === 'CANCELLED'

export const visitIsOpen = (visit: SchoolVisit) => !settled(visit.phase)

const movablePhases: readonly EventPhase[] = ['DRAFT', 'PLANNED', 'CONFIRMED']

export const programmeCanMove = (trip: MissionTrip) => movablePhases.includes(trip.phase)

function openVisit(trip: MissionTrip, visitId: string) {
  const visit = trip.schoolVisits.find((v) => v.id === visitId)
  if (!visit) throw new UserFacingError('This school visit no longer exists.')
  if (!visitIsOpen(visit))
    throw new UserFacingError(`The visit to ${visit.schoolName} is ${label(visit.phase).toLowerCase()}, so it cannot change.`)
  return visit
}

const withVisit = (trip: MissionTrip, visit: SchoolVisit, next: Partial<SchoolVisit>) =>
  trip.schoolVisits.map((v) => (v === visit ? { ...v, ...next } : v))

export async function rescheduleVisit(id: string, version: number, visitId: string, date: string) {
  assertAllowed(signedInUser, 'event.edit', eventContext(id))
  await eventStore.refreshOne(id)
  const trip = storedTrip(id, version)
  if (!programmeCanMove(trip)) throw new UserFacingError(`The trip is ${label(trip.phase).toLowerCase()}, so its visits cannot be rescheduled.`)
  const visit = openVisit(trip, visitId)
  if (!isIsoDate(date)) throw new UserFacingError('Enter the new date as YYYY-MM-DD.')
  if (date === visit.date) throw new UserFacingError('Choose a different date to reschedule the visit.')
  if (outsideTrip(trip, date)) throw new UserFacingError(outsideMessage(`The visit to ${visit.schoolName}`))
  return rescheduled(trip, version, { schoolVisits: withVisit(trip, visit, { date }) }, [
    change(`Visit to ${visit.schoolName}`, visit.date, date),
  ])
}

export async function cancelVisit(id: string, version: number, visitId: string) {
  assertAllowed(signedInUser, 'event.edit', eventContext(id))
  await eventStore.refreshOne(id)
  const trip = storedTrip(id, version)
  if (!programmeCanMove(trip)) throw new UserFacingError(`The trip is ${label(trip.phase).toLowerCase()}, so its visits cannot be cancelled.`)
  const visit = openVisit(trip, visitId)
  return rescheduled(trip, version, { schoolVisits: withVisit(trip, visit, { phase: 'CANCELLED' }) }, [
    change(`Visit to ${visit.schoolName} cancelled`, visit.date, null),
  ])
}

export async function createRetreat(id: string, version: number, firstDate: string, venue: string) {
  assertAllowed(signedInUser, 'event.edit', eventContext(id))
  await eventStore.refreshOne(id)
  const trip = storedTrip(id, version)
  if (!programmeCanMove(trip)) throw new UserFacingError(`The trip is ${label(trip.phase).toLowerCase()}, so a retreat cannot be added.`)
  if (trip.retreat.length) throw new UserFacingError('This trip already has a retreat.')
  if (!isIsoDate(firstDate)) throw new UserFacingError('Enter the first retreat day as YYYY-MM-DD.')
  if (!venue.trim()) throw new UserFacingError('Enter the retreat venue.')
  const retreat: RetreatDay[] = ([1, 2, 3] as const).map((dayNumber, i) => ({
    dayNumber,
    localDate: addDays(firstDate, i),
    venue: venue.trim(),
    state: 'PLANNED',
    sessions: [],
    attendance: {},
    schoolCounts: [],
  }))
  const problem = retreatDatesProblem({ ...trip, retreat })
  if (problem) throw new UserFacingError(problem)
  return rescheduled(trip, version, { retreat }, [change('Retreat', null, `${retreat[0].localDate} to ${retreat[2].localDate}`)])
}

export async function shiftProgramme(id: string, version: number, days: number) {
  assertAllowed(signedInUser, 'event.edit', eventContext(id))
  await eventStore.refreshOne(id)
  const trip = storedTrip(id, version)
  if (!Number.isInteger(days) || days === 0) throw new UserFacingError('Move the programme by a whole number of days.')
  if (Math.abs(days) > 365) throw new UserFacingError('Move the programme by at most 365 days at a time.')
  if (!programmeCanMove(trip))
    throw new UserFacingError(`The trip is ${label(trip.phase).toLowerCase()}, so its programme cannot move.`)
  const input: MissionInput = { ...trip, plannedArrival: shift(trip.plannedArrival, days), plannedDeparture: shift(trip.plannedDeparture, days) }
  assertValid(input, id)
  const direction = days > 0 ? 'later' : 'earlier'
  return rescheduled(
    trip,
    version,
    {
      plannedArrival: input.plannedArrival,
      plannedDeparture: input.plannedDeparture,
      schoolVisits: trip.schoolVisits.map((v) => (settled(v.phase) ? v : { ...v, date: shift(v.date, days) })),
      activities: trip.activities.map((a) => (settled(a.phase) ? a : { ...a, date: shift(a.date, days) })),
      retreat: trip.retreat.map((d) =>
        settled(d.state)
          ? d
          : { ...d, localDate: shift(d.localDate, days), sessions: d.sessions.map((s) => ({ ...s, start: shift(s.start, days), end: shift(s.end, days) })) },
      ),
    },
    [change(`Whole programme moved ${Math.abs(days)} days ${direction}`, trip.plannedArrival, input.plannedArrival)],
  )
}

const trimMissionInput = (input: MissionInput): MissionInput => ({
  ...input,
  title: input.title.trim(),
  occurrenceCode: input.occurrenceCode.trim(),
  cycleLabel: input.cycleLabel.trim(),
  venue: input.venue.trim(),
})

export async function createMission(input: MissionInput) {
  assertAllowed(signedInUser, 'event.edit', organizationContext())
  await eventStore.refresh()
  const clean = trimMissionInput(input)
  assertValid(clean)
  const draft: Draft<StoredMission> = {
    ...clean,
    type: 'MISSION_TRIP',
    programmeRevision: 1,
    participants: [],
    activities: [],
    schoolVisits: [],
    retreat: [],
    logistics: [],
    approvals: [],
  }
  return (await eventStore.createAsync(draft as Draft<EventEntry>)) as StoredMission
}

export async function updateMission(id: string, version: number, input: MissionInput) {
  assertAllowed(signedInUser, 'event.edit', eventContext(id))
  await eventStore.refreshOne(id)
  const trip = storedTrip(id, version)
  const clean = trimMissionInput(input)
  assertValid(clean, id)
  const changes: Partial<Draft<StoredMission>> = {
    ...clean,
    programmeRevision: trip.programmeRevision + (startsNewRevision(trip, clean) ? 1 : 0),
    scheduleHistory: [...(trip.scheduleHistory ?? []), ...tripChanges(trip, clean)],
  }
  return (await eventStore.updateAsync(id, version, changes as Partial<Draft<EventEntry>>)) as StoredMission
}

export interface SchoolDayCountChange {
  dayNumber: RetreatDay['dayNumber']
  schoolName: string
  planned: number | null
  actual: number | null
}

const badCount = (n: number | null) => n !== null && (!Number.isInteger(n) || n < 0)

/**
 * Acts as the signed-in user only. Permission and EVENT scope are checked before the stored values are compared,
 * so an unchanged submission cannot skip the check or probe a mission outside the actor's scope.
 */
export async function recordSchoolDayCount(id: string, version: number, change: SchoolDayCountChange) {
  const scope = eventContext(id)
  if (!can(signedInUser, 'event.edit', scope) && !can(signedInUser, 'mission.editPlannedCount', scope)) {
    assertAllowed(signedInUser, 'event.edit', scope)
  }
  const trip = await eventStore.refreshOne(id)
  if (!trip || !isMission(trip)) throw new ConflictError(null)
  if (trip.version !== version) throw new ConflictError(trip)
  if (trip.archivedAt) throw new UserFacingError('This mission trip is archived. Restore it before changing it.')
  if (trip.phase === 'CANCELLED') throw new UserFacingError('This mission trip is cancelled, so school counts cannot be changed.')
  const day = trip.retreat.find((d) => d.dayNumber === change.dayNumber)
  const current = day?.schoolCounts.find((c) => c.schoolName === change.schoolName)
  if (!day || !current) throw new UserFacingError('This school count no longer exists.')
  if (badCount(change.planned) || badCount(change.actual)) throw new UserFacingError('Enter a whole number of students, 0 or more.')
  if (change.planned !== current.planned) assertAllowed(signedInUser, 'mission.editPlannedCount', scope)
  if (day.state === 'CANCELLED')
    throw new UserFacingError(`Day ${day.dayNumber} is cancelled, so its counts cannot be changed.`)
  const retreat = trip.retreat.map((d) =>
    d !== day
      ? d
      : { ...d, schoolCounts: d.schoolCounts.map((c) => (c !== current ? c : { ...c, planned: change.planned, actual: change.actual })) },
  )
  return (await eventStore.updateAsync(id, version, { retreat } as Partial<Draft<EventEntry>>)) as StoredMission
}
