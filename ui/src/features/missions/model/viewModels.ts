import { formatDate, formatDateTime, orgTodayIso } from '@/lib/dates'
import type { Confirmation } from '@/lib/records/types'
import type {
  GrantedPlace,
  LogisticsItem,
  Mission,
  OperationsPack,
  ProgrammeEvent,
  RetreatDay,
  RetreatSession,
  ScheduleChange,
  SchoolVisit,
  VolunteerAssignment,
} from '../api/types'
import { gateLabels, isClosed, label, type ApprovalCategory, type ApprovalOutcome, type EventType, type Gate, type PhaseCommand, type RetreatDayState } from './enums'

export type { Confirmation }

const NOUNS: Record<EventType, string> = {
  MISSION_TRIP: 'mission trip',
  SCHOOL_VISIT: 'school visit',
  RETREAT: 'retreat',
  GND: 'event',
  GRADUATE_CHARITY: 'event',
  HARAMBEE: 'event',
  OTHER: 'event',
}
export const nounOf = (type: EventType) => NOUNS[type]

/** Every mission trip and event has one page. The parts of a trip are shown on the trip's own page. */
export const hrefOf = (event: Pick<ProgrammeEvent, 'id' | 'type'>) => `/${event.type === 'MISSION_TRIP' ? 'missions' : 'events'}/${encodeURIComponent(event.id)}`

export const datesOf = (event: Pick<ProgrammeEvent, 'starts_on' | 'ends_on'>): string | null => {
  if (!event.starts_on) return null
  return event.ends_on && event.ends_on !== event.starts_on ? `${formatDate(event.starts_on)} to ${formatDate(event.ends_on)}` : formatDate(event.starts_on)
}

export const canChange = (event: ProgrammeEvent) => event.can_edit && !event.archived_at && !isClosed(event.phase)
/** Its dates and its parts can still move. */
export const isMovable = (event: ProgrammeEvent) => !event.archived_at && !isClosed(event.phase) && event.phase !== 'IN_PROGRESS'
/** What happened can be written down until the event is archived, also after it is over. */
export const canRecord = (event: ProgrammeEvent) => event.can_record && !event.archived_at && event.phase !== 'CANCELLED'
/** An event is archived once it is over, or while it is still a draft. A retreat stays with its trip. */
export const canArchive = (event: ProgrammeEvent) =>
  event.can_edit && !event.archived_at && event.type !== 'RETREAT' && (isClosed(event.phase) || event.phase === 'DRAFT')

export const quantityOf = (quantity: number | null, unit: string): string | null => (quantity === null ? null : `${quantity} ${unit}`.trim())
export const isShort = (item: LogisticsItem) =>
  item.state !== 'CANCELLED' && item.required_quantity !== null && (item.confirmed_quantity ?? 0) < item.required_quantity

export const timesOf = (session: Pick<RetreatSession, 'start_time' | 'end_time'>): string | null =>
  session.start_time && session.end_time ? `${session.start_time.slice(0, 5)} to ${session.end_time.slice(0, 5)}` : null

/** Why a session does not take place although nobody cancelled the session itself. */
export function calledOff({ day, retreat }: Pick<RetreatSession, 'day' | 'retreat'>): string | null {
  if (retreat.phase === 'CANCELLED') return 'The retreat is cancelled, so this session does not take place.'
  if (day.state === 'CANCELLED') return `Day ${day.day_number} is cancelled, so this session does not take place.`
  return null
}

export const placeHref = ({ kind, id }: GrantedPlace) => `/${kind === 'RETREAT_DAY' ? 'retreat-days' : 'retreat-sessions'}/${encodeURIComponent(id)}`

export const packFileName = (tripCode: string) => `${tripCode}-operations-pack.csv`

export const packState = (pack: OperationsPack): { label: string; tone: string } => {
  if (pack.is_open) return { label: 'Open', tone: 'bg-success/10 text-success' }
  return pack.revoked_at ? { label: 'Withdrawn', tone: 'bg-danger/10 text-danger' } : { label: 'Expired', tone: 'bg-surface-muted text-ink-soft' }
}

// --- Schedule history

const FIELD_LABELS = {
  STARTS_ON: 'First day',
  ENDS_ON: 'Last day',
  LOCAL_DATE: 'Date',
  START_TIME: 'Start time',
  END_TIME: 'End time',
  PHASE: 'Phase',
} as const
const SUBJECT_LABELS = { EVENT: 'Event', RETREAT_DAY: 'Retreat day', RETREAT_SESSION: 'Retreat session' } as const

export const scheduleFieldLabel = (change: ScheduleChange) => FIELD_LABELS[change.field]

export function scheduleValue({ field }: ScheduleChange, value: string): string | null {
  if (!value) return null
  if (field === 'PHASE') return label(value)
  return field === 'START_TIME' || field === 'END_TIME' ? value.slice(0, 5) : formatDate(value)
}

/** What was moved, by name where that part is on screen. */
export const subjectName = (change: ScheduleChange, names: ReadonlyMap<string, string>) => names.get(change.subject_id) ?? SUBJECT_LABELS[change.subject_kind]

// --- What a person is told before something happens

const RELEASES = 'Volunteers booked for it are released.'

const CHECKED: Partial<Record<EventType, string>> = {
  RETREAT: 'This works only when its three days follow each other and each has sessions',
  SCHOOL_VISIT: 'This works only when it has a date and the school has confirmed it',
}

/** A step that belongs to the event's own days, taken before they have come. */
function early({ starts_on, ends_on }: ProgrammeEvent, command: PhaseCommand, today: string): string {
  if (command === 'START' && starts_on && starts_on > today) return ` It is early: this begins on ${formatDate(starts_on)}.`
  const last = ends_on ?? starts_on
  return command === 'COMPLETE' && last && last > today ? ` It is early: the last day is ${formatDate(last)}.` : ''
}

function phaseConsequence(event: ProgrammeEvent, command: PhaseCommand): string {
  const noun = nounOf(event.type)
  const isTrip = event.type === 'MISSION_TRIP'
  const consequences: Record<PhaseCommand, string> = {
    PLAN: `“${event.title}” is shown as planned. Its details can still change.`,
    CONFIRM: isTrip
      ? 'The trip is confirmed as it is planned now. This works only when the plan is complete and approved.'
      : `“${event.title}” is confirmed as it is planned now. ${CHECKED[event.type] ?? 'This works only once it has a date'}. Everything else, such as who is responsible, volunteers and logistics, is for you to check.`,
    START: `The ${noun} is under way. Its dates can no longer change.`,
    COMPLETE: isTrip
      ? 'The trip is over. Its visits and retreat keep their own phases, so complete or cancel each of them too. Only the outcome and attendance can be recorded afterwards, and this cannot be undone.'
      : `The ${noun} is over. Only the outcome and attendance can be recorded afterwards, and this cannot be undone.`,
    CANCEL: isTrip
      ? 'The trip is called off. Every volunteer booked for the trip, its visits or its retreat is released, except where the work is already done, and approvals of the plan no longer count.'
      : `“${event.title}” is called off. ${RELEASES}`,
    REOPEN: `“${event.title}” goes back to a draft. Volunteers who were released are not booked again.`,
  }
  return consequences[command]
}

const PHASE_TITLES: Record<PhaseCommand, [title: string, confirm: string]> = {
  PLAN: ['Mark as planned?', 'Mark as planned'],
  CONFIRM: ['Confirm this plan?', 'Confirm the plan'],
  START: ['Start now?', 'Start'],
  COMPLETE: ['Complete this?', 'Complete'],
  CANCEL: ['Call this off?', 'Call it off'],
  REOPEN: ['Reopen this?', 'Reopen'],
}

/** `unmet` is what the plan still lacks, where the page knows it. The server checks again. */
export const confirmPhase = (event: ProgrammeEvent, command: PhaseCommand, unmet: readonly Gate[] = [], today = orgTodayIso()): Confirmation => ({
  title: PHASE_TITLES[command][0],
  consequence:
    phaseConsequence(event, command) +
    early(event, command, today) +
    (unmet.length && (command === 'CONFIRM' || command === 'START') ? ` Still missing: ${unmet.map((gate) => gateLabels[gate]).join(' ')}` : ''),
  confirm: PHASE_TITLES[command][1],
  permanent: command === 'COMPLETE' || command === 'CANCEL',
})

export const confirmArchive = (event: ProgrammeEvent): Confirmation => ({
  title: `Archive ${event.title}?`,
  consequence:
    `This ${nounOf(event.type)} leaves the current list and cannot be changed until it is restored.` +
    (event.phase !== 'COMPLETED' ? ` ${RELEASES}` : event.type === 'MISSION_TRIP' ? ' Volunteers booked for parts that never took place are released.' : ''),
  confirm: 'Archive',
  needsReason: true,
})

export const confirmRestore = (event: ProgrammeEvent): Confirmation => ({
  title: `Restore ${event.title}?`,
  consequence: `This ${nounOf(event.type)} returns to the current list as ${label(event.phase).toLowerCase()}. Volunteers who were released are not booked again.`,
  confirm: 'Restore',
})

export const confirmVisitDeclined = (visit: SchoolVisit): Confirmation => ({
  title: `Record that ${visit.school_name} declined?`,
  consequence: 'The trip cannot be confirmed while a school that is still on its plan has not agreed. Cancel the visit if it will not take place.',
  confirm: 'Record as declined',
})

export const confirmDayState = (day: RetreatDay, state: RetreatDayState): Confirmation => {
  const name = `day ${day.day_number}`
  const consequences: Record<RetreatDayState, string> = {
    PLANNED: `Day ${day.day_number} is part of the plan again. Volunteers who were released are not booked again.`,
    IN_PROGRESS: `Day ${day.day_number} is under way, and its date can no longer change.`,
    COMPLETED: `Day ${day.day_number} is over. Its venue, sessions and planned counts can no longer change, and this cannot be undone. Attendance can still be recorded.`,
    CANCELLED: `Day ${day.day_number} is called off, and its volunteers are released. The retreat keeps its other days.`,
  }
  const titles: Record<RetreatDayState, [string, string]> = {
    PLANNED: [`Plan ${name} again?`, 'Plan it again'],
    IN_PROGRESS: [`Start ${name}?`, 'Start'],
    COMPLETED: [`Complete ${name}?`, 'Complete'],
    CANCELLED: [`Call off ${name}?`, 'Call it off'],
  }
  return { title: titles[state][0], consequence: consequences[state], confirm: titles[state][1], permanent: state === 'COMPLETED' || state === 'CANCELLED' }
}

export const confirmCancelSession = (session: RetreatSession): Confirmation => ({
  title: `Cancel ${session.title}?`,
  consequence: 'The session stays on the day as cancelled, and its volunteers are released. Any approval of the current plan no longer counts.',
  confirm: 'Cancel the session',
  permanent: true,
})

export const periodOf = ({ starts_at, ends_at }: Pick<VolunteerAssignment, 'starts_at' | 'ends_at'>) => `${formatDateTime(starts_at)} to ${formatDateTime(ends_at)}`

export const confirmBooking = (booking: VolunteerAssignment): Confirmation => ({
  title: `Confirm ${booking.member_name}?`,
  consequence: booking.exclusive
    ? `${booking.member_name} is booked for ${booking.place} from ${periodOf(booking)} and cannot be booked anywhere else in that time, including ${booking.buffer_before} minutes before and ${booking.buffer_after} minutes after.`
    : `${booking.member_name} is booked for ${booking.place} from ${periodOf(booking)}. They can take on other work in that time.`,
  confirm: 'Confirm volunteer',
})

export const confirmRelease = (booking: VolunteerAssignment): Confirmation => ({
  title: `Release ${booking.member_name}?`,
  consequence:
    `${booking.member_name} is no longer booked for ${booking.place}. ` +
    'A released booking cannot be taken up again; propose them anew instead.',
  confirm: 'Release',
  permanent: true,
})

const DECISIONS: Record<ApprovalOutcome, { title: string; confirm: string; consequence: string }> = {
  APPROVED: { title: 'Approve', confirm: 'Approve', consequence: 'Your approval counts only for the plan as it stands. If the plan changes, somebody has to decide again.' },
  REJECTED: { title: 'Reject', confirm: 'Reject', consequence: 'The trip is blocked until the plan changes or somebody approves it. No reason is kept with the decision, so tell the coordinator what has to change.' },
  WITHDRAWN: { title: 'Withdraw approval of', confirm: 'Withdraw approval', consequence: 'The plan has no approval here again, so the trip cannot be confirmed until somebody approves it.' },
}

export const confirmDecision = (trip: Mission, category: ApprovalCategory, outcome: ApprovalOutcome): Confirmation => ({
  title: `${DECISIONS[outcome].title} revision ${trip.programme_revision}: ${label(category).toLowerCase()}?`,
  consequence: `${DECISIONS[outcome].consequence} The decision is recorded under your name and can never be edited or removed.`,
  confirm: DECISIONS[outcome].confirm,
  permanent: outcome !== 'APPROVED',
})

export const confirmWithdrawPack = (pack: OperationsPack): Confirmation => ({
  title: 'Withdraw this operations pack?',
  consequence: `The pack prepared on ${formatDateTime(pack.created_at)} can no longer be downloaded, and its contents are removed here. Copies already downloaded are not affected.`,
  confirm: 'Withdraw',
  permanent: true,
})
