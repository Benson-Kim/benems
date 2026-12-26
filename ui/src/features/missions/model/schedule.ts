import { addDays, formatDate, orgTimeZone, partsOfIso } from '@/lib/dates'
import type { Confirmation } from '@/lib/records/types'
import type { Mission, ProgrammeEvent, RescheduleInput, RetreatDay, RetreatSession, ScheduleMove } from '../api/types'
import { timeOf } from './drafts'
import { isMovable } from './viewModels'

/** One part of a programme that can still move, as it was when the person began. */
export interface SchedulePart {
  kind: ScheduleMove['kind']
  id: string
  version: number
  name: string
  /** The first day, the date of a retreat day, or the start of a session. */
  from: string | null
  /** The last day or the end. A retreat day has only its date. */
  until: string | null
  /** The day of the retreat a session belongs to. */
  dayId?: string
}

export type Times = Pick<SchedulePart, 'from' | 'until'>
export type ScheduleDraft = Readonly<Record<string, Times>>

const eventPart = (event: ProgrammeEvent, name: string): SchedulePart => ({
  kind: 'EVENT',
  id: event.id,
  version: event.version,
  name,
  from: event.starts_on,
  until: event.ends_on,
})

/** The retreat itself is left out: it takes its dates from its days. */
export function partsOf(trip: Mission, activities: readonly ProgrammeEvent[], days: readonly RetreatDay[], sessions: readonly RetreatSession[]): SchedulePart[] {
  const open = days.filter((day) => day.state === 'PLANNED' || day.state === 'CANCELLED')
  return [
    ...(isMovable(trip) ? [eventPart(trip, 'The whole trip')] : []),
    ...activities.filter((event) => event.type !== 'RETREAT' && isMovable(event)).map((event) => eventPart(event, event.title)),
    ...open.flatMap((day): SchedulePart[] => [
      { kind: 'RETREAT_DAY', id: day.id, version: day.version, name: `Retreat day ${day.day_number}`, from: day.local_date, until: null },
      ...sessions
        .filter((session) => session.day.id === day.id && session.state === 'PLANNED')
        .map(
          (session): SchedulePart => ({
            kind: 'RETREAT_SESSION',
            id: session.id,
            version: session.version,
            name: `Day ${day.day_number}: ${session.title}`,
            from: timeOf(session.start_time),
            until: timeOf(session.end_time),
            dayId: day.id,
          }),
        ),
    ]),
  ]
}

export const timesIn = (draft: ScheduleDraft, part: SchedulePart): Times => draft[part.id] ?? { from: part.from, until: part.until }

const NAMES = { EVENT: ['starts_on', 'ends_on'], RETREAT_DAY: ['local_date', null], RETREAT_SESSION: ['start_time', 'end_time'] } as const

/** Only what the person changed, each with the version they saw. */
export function movesOf(parts: readonly SchedulePart[], draft: ScheduleDraft): ScheduleMove[] {
  return parts.flatMap((part) => {
    const next = timesIn(draft, part)
    const [first, last] = NAMES[part.kind]
    const changes = {
      ...(next.from !== part.from && { [first]: next.from }),
      ...(last && next.until !== part.until && { [last]: next.until }),
    }
    return Object.keys(changes).length ? [{ kind: part.kind, id: part.id, version: part.version, ...changes } as ScheduleMove] : []
  })
}

function partProblem(part: SchedulePart, { from, until }: Times): string | null {
  if (part.kind === 'RETREAT_SESSION') {
    if (Boolean(from) !== Boolean(until)) return `${part.name}: give both the start and the end, or neither.`
    return from && until && until <= from ? `${part.name}: the end must be after the start.` : null
  }
  if ([from, until].some((date) => date !== null && !partsOfIso(date))) return `${part.name}: enter a valid date.`
  if (until && !from) return `${part.name}: give the first day before the last one.`
  return from && until && until < from ? `${part.name}: the last day cannot be before the first one.` : null
}

/** The server checks the whole programme again, including parts that are not listed here. */
export function movesProblem(parts: readonly SchedulePart[], draft: ScheduleDraft): string | null {
  for (const part of parts) {
    const problem = partProblem(part, timesIn(draft, part))
    if (problem) return problem
  }
  const dates = parts.filter((part) => part.kind === 'RETREAT_DAY').map((part) => timesIn(draft, part).from)
  const [first] = dates
  const isInOrder = dates.every((date) => date === null) || (first !== null && dates.every((date, index) => date === addDays(first, index)))
  if (dates.length === 3 && !isInOrder) return 'The three retreat days need dates that follow each other.'
  return movesOf(parts, draft).length ? null : 'Change at least one date or time first.'
}

/** Moving the first retreat day takes the other two with it, because the three follow each other. */
export function withTimes(parts: readonly SchedulePart[], draft: ScheduleDraft, part: SchedulePart, change: Partial<Times>): ScheduleDraft {
  const next = { ...draft, [part.id]: { ...timesIn(draft, part), ...change } }
  const days = parts.filter((one) => one.kind === 'RETREAT_DAY')
  if (part.kind !== 'RETREAT_DAY' || days.length !== 3 || days[0].id !== part.id) return next
  const first = next[part.id].from
  return { ...next, ...Object.fromEntries(days.map((day, index) => [day.id, { from: first && addDays(first, index), until: null }])) }
}

/** The same parts in the same versions, so what the person sees is still what is saved. */
export const isSameSchedule = (a: readonly SchedulePart[], b: readonly SchedulePart[]) =>
  a.length === b.length && a.every((part, index) => part.id === b[index].id && part.version === b[index].version)

export function confirmReschedule(trip: Mission, input: RescheduleInput): Confirmation {
  const follows =
    'Booked volunteers move with the part they are booked for. Earlier approvals no longer count. If a booked volunteer is not free at the new time, nothing is moved at all.'
  if ('changes' in input) {
    const count = input.changes.length
    return { title: 'Change these dates?', consequence: `${count === 1 ? 'One part' : `${count} parts`} of the programme ${count === 1 ? 'moves' : 'move'}. ${follows}`, confirm: 'Change the dates' }
  }
  const days = Math.abs(input.shift_days)
  const way = `${days} ${days === 1 ? 'day' : 'days'} ${input.shift_days > 0 ? 'later' : 'earlier'}`
  const arrival = trip.starts_on ? ` The trip then starts on ${formatDate(addDays(trip.starts_on, input.shift_days))}.` : ''
  return { title: `Move everything ${way}?`, consequence: `The trip, its visits and its retreat all move ${way}.${arrival} Parts that are completed or cancelled keep their dates. ${follows}`, confirm: 'Move the programme' }
}

const wallClock = new Intl.DateTimeFormat('en-CA', {
  timeZone: orgTimeZone,
  hourCycle: 'h23',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
})

const asUtc = (at: Date) => {
  const part = Object.fromEntries(wallClock.formatToParts(at).map(({ type, value }) => [type, Number(value)]))
  return Date.UTC(part.year, part.month - 1, part.day, part.hour, part.minute)
}

/** The moment a date and time on the organization's clock name, whichever time zone this computer is in. */
export function momentOf(date: string, time: string): string | null {
  if (!partsOfIso(date) || !/^\d{2}:\d{2}$/.test(time)) return null
  const guess = Date.parse(`${date}T${time}:00Z`)
  if (Number.isNaN(guess)) return null
  return new Date(guess - (asUtc(new Date(guess)) - guess)).toISOString()
}
