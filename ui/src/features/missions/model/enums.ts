export const EVENT_TYPES = ['MISSION_TRIP', 'SCHOOL_VISIT', 'RETREAT', 'GND', 'GRADUATE_CHARITY', 'HARAMBEE', 'OTHER'] as const
export type EventType = (typeof EVENT_TYPES)[number]
/** Mission trips, school visits and retreats are planned on their own forms. */
export const PLAIN_EVENT_TYPES = ['GND', 'GRADUATE_CHARITY', 'HARAMBEE', 'OTHER'] as const satisfies readonly EventType[]

export const EVENT_PHASES = ['DRAFT', 'PLANNED', 'CONFIRMED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED'] as const
export type EventPhase = (typeof EVENT_PHASES)[number]

export const PHASE_COMMANDS = ['PLAN', 'CONFIRM', 'START', 'COMPLETE', 'CANCEL', 'REOPEN'] as const
export type PhaseCommand = (typeof PHASE_COMMANDS)[number]

export type Readiness = 'READY' | 'REVIEW_REQUIRED' | 'BLOCKED' | 'CANCELLED'

export type Gate =
  | 'DATES_MISSING'
  | 'RETREAT_MISSING'
  | 'RETREAT_DAYS_NOT_CONSECUTIVE'
  | 'OUTSIDE_TRIP'
  | 'SESSIONS_MISSING'
  | 'VISIT_NOT_CONFIRMED'
  | 'OPERATIONS_APPROVAL'
  | 'SCHOOL_PERMISSION_APPROVAL'
  | 'SAFEGUARDING_APPROVAL'

export const PRIMARY_GROUPS = ['US_BOARD', 'GRAD_LEADER', 'GRADUATE_ATTENDEE', 'OTHER_ADULT'] as const
export type PrimaryGroup = (typeof PRIMARY_GROUPS)[number]

export const RSVPS = ['NOT_CONTACTED', 'INVITED', 'CONFIRMED', 'DECLINED', 'UNKNOWN'] as const
export type Rsvp = (typeof RSVPS)[number]

export const ATTENDANCES = ['NOT_RECORDED', 'ATTENDED', 'ABSENT', 'EXCUSED'] as const
export type Attendance = (typeof ATTENDANCES)[number]

export const SCHOOL_CONFIRMATIONS = ['PENDING', 'CONFIRMED', 'DECLINED'] as const
export type SchoolConfirmation = (typeof SCHOOL_CONFIRMATIONS)[number]

export type RetreatDayState = 'PLANNED' | 'IN_PROGRESS' | 'COMPLETED' | 'CANCELLED'
export type SessionState = 'PLANNED' | 'CANCELLED'

export const VOLUNTEER_ROLES = ['TRIP_MEMBER', 'FACILITATOR', 'DRIVER', 'COORDINATOR', 'SUPPORT'] as const
export type VolunteerRole = (typeof VOLUNTEER_ROLES)[number]
export type AssignmentStatus = 'PROPOSED' | 'CONFIRMED' | 'RELEASED'

export const LOGISTICS_CATEGORIES = ['TRANSPORT', 'VENUE', 'MEALS', 'MATERIALS', 'OTHER'] as const
export type LogisticsCategory = (typeof LOGISTICS_CATEGORIES)[number]
export const LOGISTICS_STATES = ['DRAFT', 'REQUESTED', 'CONFIRMED', 'CANCELLED'] as const
export type LogisticsState = (typeof LOGISTICS_STATES)[number]

export const APPROVAL_CATEGORIES = ['OPERATIONS', 'SCHOOL_PERMISSION', 'SAFEGUARDING'] as const
export type ApprovalCategory = (typeof APPROVAL_CATEGORIES)[number]
export const APPROVAL_OUTCOMES = ['APPROVED', 'REJECTED', 'WITHDRAWN'] as const
export type ApprovalOutcome = (typeof APPROVAL_OUTCOMES)[number]

export type ScheduleSubject = 'EVENT' | 'RETREAT_DAY' | 'RETREAT_SESSION'
export type ScheduleField = 'STARTS_ON' | 'ENDS_ON' | 'LOCAL_DATE' | 'START_TIME' | 'END_TIME' | 'PHASE'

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

const TONES: Record<string, string> = {}
for (const code of ['CONFIRMED', 'ATTENDED', 'DONE', 'APPROVED', 'COMPLETED']) TONES[code] = success
for (const code of ['DECLINED', 'ABSENT', 'BLOCKED', 'REJECTED', 'CANCELLED']) TONES[code] = danger
for (const code of ['PENDING', 'INVITED', 'REQUESTED', 'IN_PROGRESS', 'EXCUSED', 'SENT_BACK']) TONES[code] = warning

export const toneFor = (code: string) => TONES[code] ?? neutral

export const commandLabels: Record<PhaseCommand, string> = {
  PLAN: 'Mark as planned',
  CONFIRM: 'Confirm',
  START: 'Start',
  COMPLETE: 'Complete',
  CANCEL: 'Cancel it',
  REOPEN: 'Reopen',
}

export const gateLabels: Record<Gate, string> = {
  DATES_MISSING: 'The trip has no arrival or departure date.',
  RETREAT_MISSING: 'No retreat is planned.',
  RETREAT_DAYS_NOT_CONSECUTIVE: 'The three retreat days need dates that follow each other.',
  OUTSIDE_TRIP: 'A visit or a retreat day falls outside the trip.',
  SESSIONS_MISSING: 'A retreat day has no sessions.',
  VISIT_NOT_CONFIRMED: 'A school has not confirmed its visit.',
  OPERATIONS_APPROVAL: 'Operations have not approved this plan.',
  SCHOOL_PERMISSION_APPROVAL: 'School permission is not approved for this plan.',
  SAFEGUARDING_APPROVAL: 'Safeguarding is not approved for this plan.',
}

/** The steps a retreat day can take next, from each state. The server decides again. */
export const DAY_STEPS: Record<RetreatDayState, readonly RetreatDayState[]> = {
  PLANNED: ['IN_PROGRESS', 'CANCELLED'],
  IN_PROGRESS: ['COMPLETED', 'CANCELLED'],
  COMPLETED: [],
  CANCELLED: ['PLANNED'],
}

export const LOGISTICS_STEPS: Record<LogisticsState, readonly LogisticsState[]> = {
  DRAFT: ['REQUESTED', 'CANCELLED'],
  REQUESTED: ['DRAFT', 'CONFIRMED', 'CANCELLED'],
  CONFIRMED: ['REQUESTED', 'CANCELLED'],
  CANCELLED: ['DRAFT'],
}

export const isClosed = (phase: EventPhase) => phase === 'COMPLETED' || phase === 'CANCELLED'
