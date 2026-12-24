import type { DutyInput, HandoverInput, MemberInput, TaskInput, TaskStep } from '../api/types'
import { addDays, partsOfIso } from '@/lib/dates'

export const MAX_NAME = 150
export const MAX_COUNTY = 128
export const MAX_TITLE = 120
export const MAX_DESCRIPTION = 500
export const MIN_REASON = 3
export const MAX_REASON = 500
export const MAX_COLLABORATORS = 50
export const MAX_ACCOUNT_ID = 36

/** The server's account ids, or the numbered ones of the demo records. */
const ACCOUNT_ID = /^([0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|USR-\d{3,})$/i

export const cleanLine = (text: string) => text.trim().replace(/\s+/g, ' ')

const tooLong = (text: string, max: number, what: string) => (text.trim().length > max ? `Keep the ${what} to ${max} characters or fewer.` : null)
const badDate = (iso: string | null, what: string) => (iso && !partsOfIso(iso) ? `Enter a valid ${what}.` : null)

/** The first thing wrong, or null. */
const firstOf = (...problems: (string | null | false)[]) => problems.find((problem) => Boolean(problem)) || null

export const memberProblem = (input: MemberInput): string | null =>
  firstOf(
    cleanLine(input.name).split(' ').length < 2 && 'Enter the member’s first and last name.',
    tooLong(input.name, MAX_NAME, 'name'),
    tooLong(input.county, MAX_COUNTY, 'county'),
    badDate(input.since, 'start date'),
    badDate(input.active_until, 'end date'),
    Boolean(input.since && input.active_until && input.active_until < input.since) && 'Active until cannot be before the date they joined.',
  )

export const dutyProblem = (input: DutyInput): string | null =>
  firstOf(
    !input.member_id && 'Choose who holds the duty.',
    input.scope_type === 'EVENT' && !input.scope_id && 'Choose the event the duty is for.',
    input.scope_type === 'SCHOOL' && !input.scope_id && 'Choose the school the duty is for.',
    badDate(input.from_date, 'first day'),
    badDate(input.until_date, 'last day'),
    Boolean(input.from_date && input.until_date && input.until_date < input.from_date) && 'A duty cannot end before it starts.',
  )

export function handoverProblem(input: HandoverInput, duty: { member_id: string; from_date: string | null }): string | null {
  return firstOf(
    !input.to_member_id && 'Choose who takes the duty over.',
    input.to_member_id === duty.member_id && 'Choose someone other than the person who holds the duty.',
    !input.until_date && 'Enter the last day of the person handing over.',
    badDate(input.until_date, 'last day'),
    Boolean(duty.from_date && input.until_date < duty.from_date) && 'A duty cannot end before it starts.',
  )
}

/** The next person starts the day after, so the duty is never held twice or by nobody. */
export const handoverStart = (untilDate: string) => addDays(untilDate, 1)

export const taskProblem = (input: TaskInput): string | null =>
  firstOf(
    !input.title.trim() && 'Enter a title for the task.',
    tooLong(input.title, MAX_TITLE, 'title'),
    tooLong(input.description, MAX_DESCRIPTION, 'description'),
    !input.owner_id && 'Choose the team member accountable for this task.',
    input.collaborator_ids.includes(input.owner_id) && 'The owner is already on the task; choose other members as collaborators.',
    input.collaborator_ids.length > MAX_COLLABORATORS && `A task has at most ${MAX_COLLABORATORS} collaborators.`,
    badDate(input.due_date, 'due date'),
    input.required_for_event && !input.event_id && 'Link an event before marking the task as required for it.',
  )

export const needsReason = (command: TaskStep['command']) => command === 'BLOCK' || command === 'CANCEL' || command === 'REOPEN'

export const reasonProblem = (reason: string): string | null =>
  firstOf(reason.trim().length < MIN_REASON && `Give a reason of at least ${MIN_REASON} characters.`, tooLong(reason, MAX_REASON, 'reason'))

export const accountIdProblem = (id: string): string | null =>
  ACCOUNT_ID.test(id.trim()) ? null : 'Enter the full account id, as shown under Users & Roles.'
