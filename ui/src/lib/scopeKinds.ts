export const SCOPE_KINDS = ['ORGANIZATION', 'EVENT', 'SCHOOL', 'RETREAT_DAY', 'RETREAT_SESSION', 'GRADUATE', 'COMMITTEE', 'DONOR_PARTNER'] as const
export type ScopeKind = (typeof SCOPE_KINDS)[number]
export const SCOPE_KIND_LABELS: Record<ScopeKind, string> = {
  ORGANIZATION: 'Whole organization',
  EVENT: 'Event',
  SCHOOL: 'School',
  RETREAT_DAY: 'Retreat day',
  RETREAT_SESSION: 'Retreat session',
  GRADUATE: 'Graduate',
  COMMITTEE: 'Committee',
  DONOR_PARTNER: 'Donor partner',
}

export const isRetreatKind = (kind: ScopeKind): boolean => kind === 'RETREAT_DAY' || kind === 'RETREAT_SESSION'

/** Where access applies, as the server describes it. */
export interface AccessPlace {
  readonly scopeType: ScopeKind
  readonly scopeRef: string
  readonly parentEventRef: string
  readonly includeDescendants: boolean
}

/** Where a grant or invitation applies, in words: the registry name, and the event a retreat belongs to. */
export function scopeLabel(access: AccessPlace): string {
  if (access.scopeType === 'ORGANIZATION') return SCOPE_KIND_LABELS.ORGANIZATION
  const name = access.scopeRef || 'unnamed'
  const parent = isRetreatKind(access.scopeType) && access.parentEventRef ? ` (${access.parentEventRef})` : ''
  const below = access.scopeType === 'COMMITTEE' ? ', with its working groups' : ', with its retreats'
  const children = access.includeDescendants ? below : ''
  return `${SCOPE_KIND_LABELS[access.scopeType]}: ${name}${parent}${children}`
}
