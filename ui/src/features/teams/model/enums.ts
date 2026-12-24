export const MEMBER_STATUSES = ['Active', 'On Leave', 'Inactive'] as const
export type MemberStatus = (typeof MEMBER_STATUSES)[number]

export const VOLUNTEER_ROLES = ['Case Owner', 'Mentor', 'Tutor'] as const
export type VolunteerRole = (typeof VOLUNTEER_ROLES)[number]

export const DUTY_TYPES = [
  'LEADERSHIP',
  'PSS',
  'MENTORING',
  'SCHOOL_COMMUNICATION',
  'ENGAGEMENT',
  'WEBSITE',
  'RETREAT_FACILITATOR',
  'TRANSPORT',
] as const
export type DutyType = (typeof DUTY_TYPES)[number]

export const DUTY_SCOPES = ['ORGANIZATION', 'EVENT', 'SCHOOL'] as const
export type DutyScopeType = (typeof DUTY_SCOPES)[number]

export const DUTY_PERIODS = ['CURRENT', 'UPCOMING', 'PAST'] as const
export type DutyPeriod = (typeof DUTY_PERIODS)[number]

export const TASK_STATES = ['TODO', 'IN_PROGRESS', 'BLOCKED', 'DONE', 'CANCELLED'] as const
export type TaskState = (typeof TASK_STATES)[number]

export const TASK_COMMANDS = ['START', 'BLOCK', 'COMPLETE', 'CANCEL', 'REOPEN'] as const
export type TaskCommand = (typeof TASK_COMMANDS)[number]

export type TaskChangeKind = 'CREATED' | 'ASSIGNED' | 'TRANSITION'

/** What the task list can be narrowed to: one state, or a group the figures above it count. */
export const TASK_SHOWS = ['OPEN', 'OVERDUE', ...TASK_STATES] as const
export type TaskShow = (typeof TASK_SHOWS)[number]

export const MEMBER_SORTS = ['name', '-name', '-created_at'] as const
export type MemberSort = (typeof MEMBER_SORTS)[number]

export const TASK_SORTS = ['-created_at', 'created_at', 'title', '-updated_at'] as const
export type TaskSort = (typeof TASK_SORTS)[number]

const neutral = 'bg-surface-muted text-ink-soft'
const success = 'bg-success/10 text-success'
const warning = 'bg-warning/10 text-warning'
const danger = 'bg-danger/10 text-danger'

export const memberStatusTones: Record<MemberStatus, string> = { Active: success, 'On Leave': warning, Inactive: neutral }

export const dutyLabels: Record<DutyType, string> = {
  LEADERSHIP: 'Leadership',
  PSS: 'PSS',
  MENTORING: 'Mentoring',
  SCHOOL_COMMUNICATION: 'School communication',
  ENGAGEMENT: 'Engagement',
  WEBSITE: 'Website',
  RETREAT_FACILITATOR: 'Retreat facilitator',
  TRANSPORT: 'Transport',
}

export const dutyScopeLabels: Record<DutyScopeType, string> = { ORGANIZATION: 'Organisation', EVENT: 'Event', SCHOOL: 'School' }

export const dutyPeriods: Record<DutyPeriod, { label: string; tone: string }> = {
  CURRENT: { label: 'Current', tone: success },
  UPCOMING: { label: 'Upcoming', tone: warning },
  PAST: { label: 'Past', tone: neutral },
}

export const taskStates: Record<TaskState, { label: string; tone: string }> = {
  TODO: { label: 'To do', tone: neutral },
  IN_PROGRESS: { label: 'In progress', tone: warning },
  BLOCKED: { label: 'Blocked', tone: danger },
  DONE: { label: 'Done', tone: success },
  CANCELLED: { label: 'Cancelled', tone: neutral },
}

export const taskShowLabel = (show: TaskShow) => (show === 'OPEN' ? 'All open' : show === 'OVERDUE' ? 'Overdue' : taskStates[show].label)

export const taskSortLabels: Record<TaskSort, string> = {
  '-created_at': 'Newest first',
  created_at: 'Oldest first',
  title: 'By title',
  '-updated_at': 'Recently changed',
}

export const taskCommandLabels: Record<TaskCommand, string> = {
  START: 'Start',
  BLOCK: 'Mark blocked',
  COMPLETE: 'Complete',
  CANCEL: 'Cancel task',
  REOPEN: 'Reopen',
}

export const isClosed = (state: TaskState) => state === 'DONE' || state === 'CANCELLED'
