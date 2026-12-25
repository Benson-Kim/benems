import type { AttendanceEntry, DayAttendance } from '../api/types'
import type { Attendance } from './enums'

/** The server takes this many people at once. */
export const MAX_ENTRIES = 100

export interface Mark {
  attendance: Attendance
  /** The version of the row the person was looking at when they chose. */
  version: number | null
}

export type AttendanceDraft = Readonly<Record<string, Mark>>

export const mark = (draft: AttendanceDraft, row: DayAttendance, attendance: Attendance): AttendanceDraft => {
  const next = { ...draft }
  if (attendance === row.attendance) delete next[row.participation_id]
  else next[row.participation_id] = { attendance, version: row.version }
  return next
}

/** Somebody else recorded this person since the choice was made, so it has to be made again. */
export const isOutdated = (draft: AttendanceDraft, row: DayAttendance) => {
  const mine = draft[row.participation_id]
  return mine !== undefined && mine.version !== row.version && mine.attendance !== row.attendance
}

export const entriesOf = (draft: AttendanceDraft, rows: readonly DayAttendance[]): AttendanceEntry[] =>
  rows.flatMap((row) => {
    const mine = draft[row.participation_id]
    return mine && mine.attendance !== row.attendance ? [{ participation_id: row.participation_id, ...mine }] : []
  })

export function attendanceProblem(draft: AttendanceDraft, rows: readonly DayAttendance[]): string | null {
  const { length } = entriesOf(draft, rows)
  if (!length) return 'Choose somebody’s attendance first.'
  if (length > MAX_ENTRIES) return `Save at most ${MAX_ENTRIES} people at a time.`
  return rows.some((row) => isOutdated(draft, row)) ? 'Somebody else recorded the people marked below. Choose again for each of them.' : null
}
