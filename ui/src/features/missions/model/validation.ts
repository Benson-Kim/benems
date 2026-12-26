import { partsOfIso } from '@/lib/dates'
import type {
  AssignmentInput,
  EventChanges,
  EventInput,
  LogisticsChanges,
  LogisticsInput,
  MissionInput,
  RetreatInput,
  SchoolCountChanges,
  SchoolCountInput,
  SessionInput,
  VisitChanges,
  VisitInput,
} from '../api/types'

export const MAX_TITLE = 96
export const MAX_EDITION = 64
export const MAX_VENUE = 200
export const MAX_OUTCOME = 1000
export const MAX_OBJECTIVE = 500
export const MAX_LABEL = 120
export const MAX_UNIT = 32
export const MAX_COUNT = 5000
export const MAX_SHIFT_DAYS = 365
export const MAX_BUFFER_MINUTES = 240
export const DEFAULT_BUFFER_MINUTES = 30
export const MAX_CONFIRMATION_REFERENCE = 64
export const MIN_PURPOSE = 10
export const MAX_PURPOSE = 300

const OCCURRENCE_CODE = /^[A-Z]{2,8}-(\d{4})(-[A-Z0-9]{1,8})?$/
/** Names a list the school keeps. The fixed start and the year leave no room for a pupil's name. */
const ROSTER_REFERENCE = /^RST-\d{2}(\d{2})?-[A-Z0-9]{1,6}$/
const CONFIRMATION_REFERENCE = /^[A-Za-z0-9][A-Za-z0-9 ./-]*$/

export const cleanLine = (text: string) => text.trim().replace(/\s+/g, ' ')

type Problem = string | null | false | undefined
/** The first thing wrong, or null. */
const firstOf = (...problems: Problem[]) => problems.find(Boolean) || null

const missing = (text: string | null, message: string) => !text?.trim() && message
const badDate = (iso: string | null | undefined, what: string) => Boolean(iso && !partsOfIso(iso)) && `Enter a valid ${what}.`
const badCount = (count: number | null | undefined) =>
  count !== null && count !== undefined && !(Number.isInteger(count) && count >= 0 && count <= MAX_COUNT) && `Enter a whole number from 0 to ${MAX_COUNT}.`

const datesProblem = (first: string | null, last: string | null, firstName: string, lastName: string) =>
  firstOf(
    badDate(first, firstName),
    badDate(last, lastName),
    Boolean(last && !first) && `Give the ${firstName} before the ${lastName}.`,
    Boolean(first && last && last < first) && `The ${lastName} cannot be before the ${firstName}.`,
  )

export const eventProblem = (input: EventInput | EventChanges): string | null =>
  firstOf(
    missing(input.title, 'Enter a title for the event.'),
    datesProblem(input.starts_on, input.ends_on, 'first day', 'last day'),
    'actual_date' in input && badDate(input.actual_date, 'actual date'),
    Boolean(input.local_time && !input.starts_on) && 'Give the first day before the time.',
  )

export function missionProblem(input: MissionInput): string | null {
  const code = OCCURRENCE_CODE.exec(input.occurrence_code)
  return firstOf(
    missing(input.title, 'Enter a title for the mission trip.'),
    !code && 'Enter an occurrence code such as MT-2028.',
    missing(input.cycle_label, 'Enter the cycle, for example 2028 cycle.'),
    Boolean(code && Number(code[1]) !== input.cycle_year) && 'The occurrence code must name the year of the cycle.',
    tripDatesProblem(input),
    Boolean(input.starts_on && Number(input.starts_on.slice(0, 4)) !== input.cycle_year) && `The arrival date must fall in ${input.cycle_year}, the year of the cycle.`,
  )
}

export const tripDatesProblem = (input: { starts_on: string | null; ends_on: string | null }) =>
  datesProblem(input.starts_on, input.ends_on, 'arrival date', 'departure date')

/** The year an occurrence code names, or null when the code is not complete. */
export const yearOfCode = (code: string): number | null => {
  const match = OCCURRENCE_CODE.exec(code)
  return match ? Number(match[1]) : null
}

export const newVisitProblem = (input: VisitInput): string | null =>
  firstOf(!input.school_id && 'Choose the school.', badDate(input.visit_date, 'date'), badCount(input.planned_count))

export const visitProblem = (input: VisitChanges): string | null =>
  firstOf(
    missing(input.title, 'Enter a title for the visit.'),
    datesProblem(input.starts_on, input.ends_on, 'first day', 'last day'),
    Boolean(input.confirmation_reference && !CONFIRMATION_REFERENCE.test(input.confirmation_reference)) &&
      'Use letters, digits, spaces, dots, slashes and dashes in the confirmation reference.',
    badCount(input.planned_count),
    badCount(input.actual_count),
  )

export const retreatProblem = (input: RetreatInput): string | null =>
  firstOf(missing(input.title, 'Enter a title for the retreat.'), badDate(input.first_date, 'first day'))

export const sessionProblem = (input: SessionInput): string | null =>
  firstOf(
    missing(input.title, 'Enter a title for the session.'),
    Boolean(input.start_time) !== Boolean(input.end_time) && 'Give both the start and the end of the session, or neither.',
    Boolean(input.start_time && input.end_time && input.end_time <= input.start_time) && 'A session must end after it starts, on the same day.',
  )

export const logisticsProblem = (input: LogisticsInput | LogisticsChanges): string | null =>
  firstOf(
    missing(input.label, 'Say what is needed.'),
    badCount(input.required_quantity),
    'confirmed_quantity' in input && badCount(input.confirmed_quantity),
  )

export const schoolCountProblem = (input: SchoolCountInput | SchoolCountChanges): string | null =>
  firstOf(
    'school_id' in input && !input.school_id && 'Choose the school.',
    badCount(input.planned_count),
    'actual_count' in input && badCount(input.actual_count),
    Boolean(input.roster_reference && !ROSTER_REFERENCE.test(input.roster_reference)) &&
      'Use the reference of the school’s own list, such as RST-27-KB, never a name.',
  )

const badBuffer = (minutes: number) => !(Number.isInteger(minutes) && minutes >= 0 && minutes <= MAX_BUFFER_MINUTES)

/** A session sets the times itself. Anywhere else somebody has to. */
export const assignmentProblem = (input: AssignmentInput): string | null =>
  firstOf(
    !input.member_id && 'Choose the volunteer.',
    !input.session_id && (!input.starts_at || !input.ends_at) && 'Say when the volunteer is needed.',
    Boolean(input.starts_at && input.ends_at && Date.parse(input.ends_at) <= Date.parse(input.starts_at)) && 'An assignment must end after it starts.',
    (badBuffer(input.buffer_before) || badBuffer(input.buffer_after)) && `Keep from 0 to ${MAX_BUFFER_MINUTES} minutes free before and after.`,
  )

export const shiftProblem = (days: number | null): string | null =>
  days === null || !Number.isInteger(days) || days === 0 || Math.abs(days) > MAX_SHIFT_DAYS
    ? `Move the programme by 1 to ${MAX_SHIFT_DAYS} days, forward or back.`
    : null

export function purposeProblem(purpose: string): string | null {
  const { length } = purpose.trim()
  if (length < MIN_PURPOSE) return `Say what the pack is for, in at least ${MIN_PURPOSE} characters.`
  return length > MAX_PURPOSE ? `Keep the purpose to ${MAX_PURPOSE} characters or fewer.` : null
}
