import type { PolicyDecision } from './permissions'

export type AccessDeniedReason =
  | 'role-denied'
  | 'out-of-scope'
  | 'grant-expired'
  | 'safeguarding-required'
  | 'conflict-recusal'
  | 'separation-of-duties'

const REASONS: ReadonlySet<string> = new Set<AccessDeniedReason>([
  'role-denied',
  'out-of-scope',
  'grant-expired',
  'safeguarding-required',
  'conflict-recusal',
  'separation-of-duties',
])

/** A refusal reason from untrusted input such as `location.state`; anything else is null. */
export function parseDenialReason(value: unknown): AccessDeniedReason | null {
  return typeof value === 'string' && REASONS.has(value) ? (value as AccessDeniedReason) : null
}

export interface DenialGuidance {
  title: string
  body: string
  /** Whether asking an access administrator can fix it; recusal and separation of duties need another person instead. */
  requestable: boolean
  requestKind: 'access' | 'renewal'
  requestLabel: string
}

export const denialGuidance: Record<AccessDeniedReason, DenialGuidance> = {
  'role-denied': {
    title: 'Your role does not include this page',
    body: 'Ask an access administrator for a role that covers this work.',
    requestable: true,
    requestKind: 'access',
    requestLabel: 'Request access',
  },
  'out-of-scope': {
    title: 'This record is outside your scope',
    body: 'Your access covers other schools, events or records. Ask for your scope to be widened if this is part of your work.',
    requestable: true,
    requestKind: 'access',
    requestLabel: 'Request wider scope',
  },
  'grant-expired': {
    title: 'Your access has expired',
    body: 'Your role grant has ended. Ask for a renewal; until it is approved you cannot open this page.',
    requestable: true,
    requestKind: 'renewal',
    requestLabel: 'Request renewal',
  },
  'safeguarding-required': {
    title: 'Safeguarding access needed',
    body: 'Safeguarding records are limited to the safeguarding focal point and staff with a safeguarding grant.',
    requestable: true,
    requestKind: 'access',
    requestLabel: 'Request a safeguarding grant',
  },
  'conflict-recusal': {
    title: 'You are recused from this record',
    body: 'You have a recorded conflict of interest with this person, so another reviewer must handle it.',
    requestable: false,
    requestKind: 'access',
    requestLabel: '',
  },
  'separation-of-duties': {
    title: 'Someone else must do this step',
    body: 'You took part in an earlier step of this record, and the same person may not approve their own work.',
    requestable: false,
    requestKind: 'access',
    requestLabel: '',
  },
}

const suffixReasons: Record<string, AccessDeniedReason> = {
  'role-denied': 'role-denied',
  'out-of-scope': 'out-of-scope',
  'owner-mismatch': 'out-of-scope',
  'grant-expired': 'grant-expired',
  'safeguarding-denied': 'safeguarding-required',
  'conflict-recusal': 'conflict-recusal',
  'separation-of-duties': 'separation-of-duties',
}

export function denialReasonOf(decision: PolicyDecision): AccessDeniedReason | null {
  if (decision.allowed) return null
  const suffix = decision.policyId.split(':').pop() ?? ''
  return suffixReasons[suffix] ?? 'role-denied'
}

/** The refusal on an access request is the requester's own text: a known reason reads as its title, anything else as itself. */
export function refusalLabel(refusal: string): string {
  const reason = parseDenialReason(refusal)
  return reason ? denialGuidance[reason].title : refusal
}

/** What the refused page sends: the request kind follows the refusal, and the path is the page itself. */
export function accessRequestFor(reason: AccessDeniedReason, why: string, pathname: string) {
  return { kind: denialGuidance[reason].requestKind, reason: why, path: pathname, refusal: reason }
}
