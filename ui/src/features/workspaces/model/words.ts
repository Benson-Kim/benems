export const OFFICES = ['chair', 'secretary', 'treasurer', 'reviewer', 'approver', 'member', 'observer'] as const
export type Office = (typeof OFFICES)[number]
export const GOVERNANCE_KINDS = ['board', 'standing_committee', 'working_group'] as const
export type GovernanceKind = (typeof GOVERNANCE_KINDS)[number]
export const MOTION_CATEGORIES = ['general', 'finance'] as const
export type MotionCategory = (typeof MOTION_CATEGORIES)[number]
export const THRESHOLDS = ['simple', 'two_thirds'] as const
export type Threshold = (typeof THRESHOLDS)[number]
export const CHOICES = ['for', 'against', 'abstain'] as const
export type Choice = (typeof CHOICES)[number]
export type MotionStatus = 'open' | 'adopted' | 'rejected' | 'withdrawn'
export type LinkState = 'proposed' | 'source_approved' | 'active' | 'revoked' | 'expired'
export type WindowState = 'planned' | 'confirmed' | 'cancelled'
export type ResourceType = 'committee_motion' | 'school_activity_window'
export type AccessMode = 'read' | 'write'
export type SensitivityTier = 'standard' | 'restricted' | 'safeguarding'

const WORDS: Record<string, string> = {
  board: 'Board',
  standing_committee: 'Standing committee',
  working_group: 'Working group',
  general: 'General',
  finance: 'Money',
  simple: 'More for than against',
  two_thirds: 'Two thirds in favour',
  for: 'For',
  against: 'Against',
  abstain: 'Abstain',
  proposed: 'Waiting for approval',
  source_approved: 'Waiting to be accepted',
  expired: 'Ended',
  committee_motion: 'Motion',
  school_activity_window: 'School visit',
}

/** A stored code in words. */
export function wordsOf(code: string): string {
  const known = WORDS[code]
  if (known) return known
  const plain = code.replaceAll('_', ' ')
  return plain.charAt(0).toUpperCase() + plain.slice(1)
}

const GOOD = 'bg-success/10 text-success'
const WAITING = 'bg-warning/10 text-warning'
const ENDED = 'bg-surface-muted text-ink-soft'

export const motionTone: Record<MotionStatus, string> = { open: WAITING, adopted: GOOD, rejected: ENDED, withdrawn: ENDED }
export const linkTone: Record<LinkState, string> = { proposed: WAITING, source_approved: WAITING, active: GOOD, revoked: ENDED, expired: ENDED }
export const windowTone: Record<WindowState, string> = { planned: WAITING, confirmed: GOOD, cancelled: ENDED }

/** What a seat does to access the person has already. The server compares roles, so the lines name the offices with a role of their own. */
export const EARLIER_ACCESS = [
  'If this person can open the committee already, the seat replaces access with the same role. A later end date, a higher level of records and access to working groups that came with it are lost.',
  'Access with another role stays until its own end date, or until an access administrator revokes it. A treasurer, approver or observer gets a role of their own, so earlier access as a committee member stays.',
  'On an ordinary committee, somebody whose access with the same role includes safeguarding records cannot be given a seat until that access is revoked.',
] as const

/** A chair may not end the seat of someone whose vote still counts, because that would choose which votes count. */
export const removalConsequence = (isAccessAdministrator: boolean): string =>
  `Their access to this committee ends at once and they are signed out. ${
    isAccessAdministrator
      ? 'Votes they cast on open motions stop counting.'
      : 'If they voted on a motion that is still open, close that vote first or ask an access administrator.'
  }`
