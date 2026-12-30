export const CYCLE_STATES = ['DRAFT', 'OPEN', 'CLOSED'] as const
export type CycleState = (typeof CYCLE_STATES)[number]
export type CycleCommand = 'OPEN' | 'CLOSE'

export const SCORE_VISIBILITIES = ['blind_until_recommendation_submitted', 'coordinator_triage_only', 'visible_to_assigned_reviewers'] as const
export type ScoreVisibility = (typeof SCORE_VISIBILITIES)[number]

export const APPLICATION_STATES = [
  'DRAFT',
  'SUBMITTED',
  'UNDER_REVIEW',
  'NEEDS_INFORMATION',
  'DECISION_READY',
  'APPROVED',
  'DECLINED',
  'WITHDRAWN',
] as const
export type ApplicationState = (typeof APPLICATION_STATES)[number]
/** Graduates are never told that a case has gathered its recommendations. */
export type PortalState = Exclude<ApplicationState, 'DECISION_READY'>

export const APPLICATION_COMMANDS = ['SUBMIT', 'REQUEST_INFORMATION', 'RECORD_INFORMATION', 'WITHDRAW'] as const
export type ApplicationCommand = (typeof APPLICATION_COMMANDS)[number]

export const APPLICATION_SORTS = ['-created_at', 'created_at', 'reference_code', '-reference_code'] as const
export type ApplicationSort = (typeof APPLICATION_SORTS)[number]

export const REVISION_KINDS = ['INITIAL', 'AMENDMENT', 'INFORMATION_REQUESTED', 'INFORMATION_RECORDED', 'RECONSIDERATION'] as const
export type RevisionKind = (typeof REVISION_KINDS)[number]

export const CHECKLIST_STATUSES = ['PENDING', 'RECEIVED', 'VERIFIED', 'WAIVED'] as const
export type ChecklistStatus = (typeof CHECKLIST_STATUSES)[number]

export const ASSIGNMENT_STATES = ['ASSIGNED', 'CONFLICT_DECLARED', 'REMOVED'] as const
export type AssignmentState = (typeof ASSIGNMENT_STATES)[number]

export const RECOMMENDATIONS = ['AWARD', 'DECLINE'] as const
export type Recommendation = (typeof RECOMMENDATIONS)[number]

export const OUTCOMES = ['APPROVED', 'DECLINED'] as const
export type Outcome = (typeof OUTCOMES)[number]

export const AWARD_STATES = ['PENDING_ACTIVATION', 'ACTIVE', 'ON_HOLD', 'COMPLETED', 'CANCELLED'] as const
export type AwardState = (typeof AWARD_STATES)[number]

export const AWARD_COMMANDS = ['ACTIVATE', 'HOLD', 'RESUME', 'COMPLETE', 'CANCEL'] as const
export type AwardCommand = (typeof AWARD_COMMANDS)[number]

export const AWARD_ACTIONS = ['CREATE', 'ACTIVATE', 'HOLD', 'RECONSIDERATION_HOLD', 'RESUME', 'COMPLETE', 'CANCEL'] as const
export type AwardAction = (typeof AWARD_ACTIONS)[number]
export type PortalAwardAction = Exclude<AwardAction, 'RECONSIDERATION_HOLD'>

export type HoldKind = '' | 'MANUAL' | 'RECONSIDERATION'
export type ReconsiderationAwardAction = 'HOLD' | 'CANCEL'

export { currencies as CURRENCIES, type Currency } from '@/lib/money'

const tones = {
  neutral: 'bg-surface-muted text-ink-soft',
  active: 'bg-action/10 text-action',
  waiting: 'bg-warning/10 text-warning',
  good: 'bg-success/10 text-success',
  bad: 'bg-danger/10 text-danger',
} as const

export interface Shown {
  readonly label: string
  readonly tone: string
}

export const cycleStates: Record<CycleState, Shown> = {
  DRAFT: { label: 'Draft', tone: tones.neutral },
  OPEN: { label: 'Open', tone: tones.good },
  CLOSED: { label: 'Closed', tone: tones.neutral },
}

export const applicationStates: Record<ApplicationState, Shown> = {
  DRAFT: { label: 'Draft', tone: tones.neutral },
  SUBMITTED: { label: 'Submitted', tone: tones.active },
  UNDER_REVIEW: { label: 'Under review', tone: tones.active },
  NEEDS_INFORMATION: { label: 'Needs information', tone: tones.waiting },
  DECISION_READY: { label: 'Decision ready', tone: tones.waiting },
  APPROVED: { label: 'Approved', tone: tones.good },
  DECLINED: { label: 'Declined', tone: tones.bad },
  WITHDRAWN: { label: 'Withdrawn', tone: tones.neutral },
}

export const portalStates: Record<PortalState, Shown> = {
  DRAFT: { label: 'Draft, not sent yet', tone: tones.neutral },
  SUBMITTED: { label: 'Sent to KenyaHELP', tone: tones.active },
  UNDER_REVIEW: { label: 'Being reviewed', tone: tones.active },
  NEEDS_INFORMATION: { label: 'KenyaHELP needs more from you', tone: tones.waiting },
  APPROVED: { label: 'Approved', tone: tones.good },
  DECLINED: { label: 'Not approved', tone: tones.bad },
  WITHDRAWN: { label: 'Withdrawn', tone: tones.neutral },
}

export const awardStates: Record<AwardState, Shown> = {
  PENDING_ACTIVATION: { label: 'Pending activation', tone: tones.waiting },
  ACTIVE: { label: 'Active', tone: tones.good },
  ON_HOLD: { label: 'On hold', tone: tones.waiting },
  COMPLETED: { label: 'Completed', tone: tones.neutral },
  CANCELLED: { label: 'Cancelled', tone: tones.bad },
}

export const portalAwardStates: Record<AwardState, Shown> = {
  ...awardStates,
  PENDING_ACTIVATION: { label: 'Approved, not started yet', tone: tones.waiting },
}

export const assignmentStates: Record<AssignmentState, Shown> = {
  ASSIGNED: { label: 'Assigned', tone: tones.active },
  CONFLICT_DECLARED: { label: 'Conflict declared', tone: tones.bad },
  REMOVED: { label: 'Removed', tone: tones.neutral },
}

export const checklistStatuses: Record<ChecklistStatus, Shown> = {
  PENDING: { label: 'Waiting', tone: tones.waiting },
  RECEIVED: { label: 'Received', tone: tones.active },
  VERIFIED: { label: 'Verified', tone: tones.good },
  WAIVED: { label: 'Waived', tone: tones.neutral },
}

export const recommendations: Record<Recommendation, Shown> = {
  AWARD: { label: 'Award', tone: tones.good },
  DECLINE: { label: 'Decline', tone: tones.bad },
}

export const outcomes: Record<Outcome, Shown> = {
  APPROVED: { label: 'Approve', tone: tones.good },
  DECLINED: { label: 'Decline', tone: tones.bad },
}

export const revisionKinds: Record<RevisionKind, string> = {
  INITIAL: 'Started',
  AMENDMENT: 'Changed',
  INFORMATION_REQUESTED: 'Information requested',
  INFORMATION_RECORDED: 'Information recorded',
  RECONSIDERATION: 'Reopened',
}

export const portalAwardActions: Record<PortalAwardAction, string> = {
  CREATE: 'Created',
  ACTIVATE: 'Activated',
  HOLD: 'Put on hold',
  RESUME: 'Resumed',
  COMPLETE: 'Completed',
  CANCEL: 'Cancelled',
}

export const awardActions: Record<AwardAction, string> = {
  ...portalAwardActions,
  RECONSIDERATION_HOLD: 'On hold while the decision is reconsidered',
}

/** Documents are not uploaded here. */
export const HAND_IN = 'Documents are handed to KenyaHELP staff, who mark them here when they arrive.'

/** `fee_statement` reads as "Fee statement". */
export const checklistLabel = (key: string) => {
  const words = key.replaceAll('_', ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}
