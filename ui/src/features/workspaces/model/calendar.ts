import { formatDateTime } from '@/lib/dates'
import { changesOf, type DraftWords } from '@/lib/records/drafts'
import type { BusySlot, Period, SchoolCalendar, SchoolWindow, WindowChanges } from '../api/types'

/** The organization's clock is always three hours ahead of UTC. */
const OFFSET = '+03:00'
const OFFSET_MS = 3 * 60 * 60 * 1000

export const instantOf = (day: string, time: string) => (day && time ? `${day}T${time}:00${OFFSET}` : '')

/** "2026-05" a number of months later. */
export function monthAfter(month: string, step: number): string {
  const [year, index] = month.split('-').map(Number)
  const moved = new Date(Date.UTC(year, index - 1 + step, 1))
  return `${moved.getUTCFullYear()}-${String(moved.getUTCMonth() + 1).padStart(2, '0')}`
}

export const periodOf = (month: string): Period => ({
  starts_at: `${month}-01T00:00:00${OFFSET}`,
  ends_at: `${monthAfter(month, 1)}-01T00:00:00${OFFSET}`,
})

const monthFormat = new Intl.DateTimeFormat('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })
export const monthName = (month: string) => monthFormat.format(new Date(`${month}-01T00:00:00Z`))

export const timesOf = ({ starts_at, ends_at }: BusySlot) => `${formatDateTime(starts_at)} to ${formatDateTime(ends_at)}`

/** The day and time of a moment on the organization's clock. */
export function clockOf(instant: string): { day: string; time: string } {
  const [day, time] = new Date(Date.parse(instant) + OFFSET_MS).toISOString().split('T')
  return { day, time: time.slice(0, 5) }
}

/** A visit as its form holds it. */
export interface VisitDraft {
  title: string
  note: string
  day: string
  from: string
  to: string
}

export const visitDraftOf = (visit: SchoolWindow | null): VisitDraft => {
  const start = visit && clockOf(visit.starts_at)
  return {
    title: visit?.title ?? '',
    note: visit?.note ?? '',
    day: start?.day ?? '',
    from: start?.time ?? '09:00',
    to: visit ? clockOf(visit.ends_at).time : '12:00',
  }
}

export const visitWords: DraftWords = {
  labels: { title: 'What it is for', note: 'Note', day: 'Day', from: 'From', to: 'To' },
  pairs: [['day', 'from', 'to']],
}

/** What this form would change. The times go along only when one was touched, because the form cannot show an end on another day. */
export function visitChanges(base: VisitDraft, draft: VisitDraft): WindowChanges {
  const { title, note, ...times } = changesOf(base, { ...draft, title: draft.title.trim(), note: draft.note.trim() })
  return {
    ...(title !== undefined && { title }),
    ...(note !== undefined && { note }),
    ...(Object.keys(times).length > 0 && slotOf(draft)),
  }
}

export const slotOf = ({ day, from, to }: Pick<VisitDraft, 'day' | 'from' | 'to'>): BusySlot => ({ starts_at: instantOf(day, from), ends_at: instantOf(day, to) })

/** What the school already has at that time, besides the visit being moved. */
export const clashesWith = ({ starts_at, ends_at }: BusySlot, calendar: SchoolCalendar, movedId?: string) =>
  entriesOf(calendar).filter(
    ({ visit, ...slot }) =>
      visit?.state !== 'cancelled' &&
      !(movedId && visit?.id === movedId) &&
      Date.parse(slot.starts_at) < Date.parse(ends_at) &&
      Date.parse(slot.ends_at) > Date.parse(starts_at),
  )

export interface CalendarEntry {
  key: string
  starts_at: string
  ends_at: string
  /** Null for a time the school is busy with someone else. */
  visit: SchoolWindow | null
}

/** Own visits and other committees' busy times in one list, in the order they start. */
export function entriesOf({ items, busy }: SchoolCalendar): CalendarEntry[] {
  return [
    ...items.map((visit) => ({ key: visit.id, starts_at: visit.starts_at, ends_at: visit.ends_at, visit })),
    ...busy.map((slot) => ({ key: `busy-${slot.starts_at}`, ...slot, visit: null })),
  ].sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at))
}
