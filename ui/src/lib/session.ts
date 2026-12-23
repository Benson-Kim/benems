import { useSyncExternalStore } from 'react'
import type { DutyScope } from './missionTypes'
import { UserFacingError } from './errors'
import { roleNames } from './roleDefinitions'

export interface ViewAs {
  role: string
  scope: DutyScope[]
}

export interface SignedInUserSnapshot {
  readonly authenticated: boolean
  readonly memberId: string
  readonly name: string
  readonly initials: string
  readonly role: string
  readonly scope: readonly DutyScope[]
  readonly grantExpiresAt: string | null
}

/** Identity handed over by an authentication flow (or a test) when a session starts. */
export interface SessionIdentity {
  memberId: string
  name: string
  initials: string
  role: string
  scope: readonly DutyScope[]
  grantExpiresAt?: string | null
}

const storageKey = 'benems.mock.viewAs'
const NON_ORG_ROLES = new Set(['Graduate', 'School representative'])
const systemAdmin: ViewAs = { role: 'System Admin', scope: [Object.freeze({ kind: 'ORGANIZATION' as const })] }

/** The mock view-as switcher and the default demo identity exist only in local development and tests. */
const isDevOrTest = (): boolean => Boolean(import.meta.env.DEV) || import.meta.env.MODE === 'test'

const isScope = (s: unknown): s is DutyScope => {
  const v = s as Record<string, unknown> | null
  if (!v || typeof v !== 'object') return false
  if (v.kind === 'ORGANIZATION') return true
  if (v.kind === 'EVENT') return typeof v.eventId === 'string' && v.eventId.trim().length > 0
  return v.kind === 'SCHOOL' && typeof v.schoolName === 'string' && v.schoolName.trim().length > 0
}

function sanitizeScopes(scopes: readonly DutyScope[]): DutyScope[] {
  const cleaned = scopes.map((s): DutyScope => {
    if (s.kind === 'ORGANIZATION') return Object.freeze({ kind: 'ORGANIZATION' })
    if (s.kind === 'EVENT') return Object.freeze({ kind: 'EVENT', eventId: s.eventId.trim() })
    return Object.freeze({ kind: 'SCHOOL', schoolName: s.schoolName.trim() })
  })
  return Object.freeze(cleaned) as unknown as DutyScope[]
}

function isValidViewAs(value: unknown): value is ViewAs {
  if (!value || typeof value !== 'object') return false
  const candidate = value as Partial<ViewAs>
  if (
    typeof candidate.role !== 'string' ||
    !(roleNames as readonly string[]).includes(candidate.role) ||
    !Array.isArray(candidate.scope) ||
    !candidate.scope.every(isScope)
  ) {
    return false
  }
  if (NON_ORG_ROLES.has(candidate.role) && candidate.scope.some((s) => s.kind === 'ORGANIZATION')) {
    return false
  }
  return true
}

function readViewAs(): ViewAs {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(storageKey) ?? 'null')
    if (isValidViewAs(parsed)) {
      return { role: parsed.role, scope: sanitizeScopes(parsed.scope) }
    }
  } catch {
    return systemAdmin
  }
  return systemAdmin
}

const listeners = new Set<() => void>()

const identityFor = (role: string) =>
  role === 'Graduate' || role === 'Selected graduate facilitator'
    ? { memberId: 'TM-04', name: 'Grace Njeri', initials: 'GN' }
    : { memberId: 'VOL-001', name: 'Grace Wanjiku', initials: 'GW' }

const signedOut: SignedInUserSnapshot = Object.freeze({
  authenticated: false,
  memberId: '',
  name: '',
  initials: '',
  role: '',
  scope: Object.freeze([]) as readonly DutyScope[],
  grantExpiresAt: null,
})

const devSnapshot = (view: ViewAs): SignedInUserSnapshot =>
  Object.freeze({
    authenticated: true,
    ...identityFor(view.role),
    role: view.role,
    scope: view.scope,
    grantExpiresAt: null,
  })

let snapshot: SignedInUserSnapshot = isDevOrTest() ? devSnapshot(readViewAs()) : signedOut

const scopesEqual = (a: readonly DutyScope[], b: readonly DutyScope[]): boolean =>
  a.length === b.length &&
  a.every((left, i) => {
    const right = b[i]
    if (left.kind !== right.kind) return false
    if (left.kind === 'EVENT' && right.kind === 'EVENT') return left.eventId === right.eventId
    if (left.kind === 'SCHOOL' && right.kind === 'SCHOOL') return left.schoolName === right.schoolName
    return true
  })

const snapshotsEqual = (a: SignedInUserSnapshot, b: SignedInUserSnapshot): boolean =>
  a.authenticated === b.authenticated &&
  a.memberId === b.memberId &&
  a.name === b.name &&
  a.initials === b.initials &&
  a.role === b.role &&
  a.grantExpiresAt === b.grantExpiresAt &&
  scopesEqual(a.scope, b.scope)

const commit = (next: SignedInUserSnapshot) => {
  if (snapshotsEqual(snapshot, next)) return
  snapshot = next
  for (const listener of [...listeners]) listener()
}

/** Written with a new value on every sign-out so other tabs always receive a storage event. */
const signOutBroadcastKey = 'benems.session.signedOut'

if (typeof window !== 'undefined') {
  window.addEventListener('storage', (event) => {
    if (event.key === signOutBroadcastKey && event.newValue !== null) {
      commit(signedOut)
      return
    }
    if (!isDevOrTest() || (event.key !== null && event.key !== storageKey)) return
    // A view-as change in another tab must never sign this tab back in
    if (!snapshot.authenticated) return
    // Storage cleared in another tab: sign out here too, never fall back to a role
    if (event.newValue === null) {
      commit(signedOut)
      return
    }
    commit(devSnapshot(readViewAs()))
  })
}

export const signedInUser = {
  get authenticated() {
    return snapshot.authenticated
  },
  get memberId() {
    return snapshot.memberId
  },
  get name() {
    return snapshot.name
  },
  get initials() {
    return snapshot.initials
  },
  get role() {
    return snapshot.role
  },
  get scope(): readonly DutyScope[] {
    return snapshot.scope
  },
  get grantExpiresAt(): string | null {
    return snapshot.grantExpiresAt
  },
}

/** Development and test only: switch the mock identity's role and scope (null restores the demo default). */
export function setViewAs(next: ViewAs | null) {
  if (!isDevOrTest()) {
    throw new UserFacingError('Switching roles is only available in local development.')
  }
  const validated = next && isValidViewAs(next) ? { role: next.role, scope: sanitizeScopes(next.scope) } : null
  try {
    if (validated) localStorage.setItem(storageKey, JSON.stringify(validated))
    else localStorage.removeItem(storageKey)
  } catch {
    // Ignore storage errors (private browsing, quota).
  }
  commit(devSnapshot(validated ?? systemAdmin))
}

/** Starts a session for an identity returned by the authentication flow. */
export function signInSession(identity: SessionIdentity) {
  const role = typeof identity.role === 'string' ? identity.role : ''
  const memberId = typeof identity.memberId === 'string' ? identity.memberId.trim() : ''
  if (!memberId || !(roleNames as readonly string[]).includes(role)) {
    throw new UserFacingError('This account could not be signed in.')
  }
  const candidate = { role, scope: [...(identity.scope ?? [])] }
  if (!isValidViewAs(candidate)) throw new UserFacingError('This account has an invalid access scope.')
  const grantExpiresAt = identity.grantExpiresAt ?? null
  if (grantExpiresAt !== null && Number.isNaN(Date.parse(grantExpiresAt))) {
    throw new UserFacingError('This account has an invalid access grant.')
  }
  commit(
    Object.freeze({
      authenticated: true,
      memberId,
      name: identity.name.trim(),
      initials: identity.initials.trim(),
      role,
      scope: sanitizeScopes(candidate.scope),
      grantExpiresAt,
    }),
  )
}

/** Development and test only: the demo identity the mock sign-in pages start. */
export function devSessionIdentity(): SessionIdentity {
  if (!isDevOrTest()) {
    throw new UserFacingError('Sign-in is not connected to the server yet.')
  }
  const view = readViewAs()
  return { ...identityFor(view.role), role: view.role, scope: view.scope, grantExpiresAt: null }
}

/** Ends the session: clears identity, role, scope and grant. It never falls back to another role. */
export function signOutSession() {
  try {
    localStorage.removeItem(storageKey)
    localStorage.setItem(signOutBroadcastKey, `${Date.now()}-${Math.random().toString(36).slice(2)}`)
  } catch {
    // Ignore storage errors (private browsing, quota).
  }
  commit(signedOut)
}

export function subscribeSession(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function getSignedInUserSnapshot(): SignedInUserSnapshot {
  return snapshot
}

const scopeToken = (s: DutyScope): string =>
  s.kind === 'ORGANIZATION'
    ? 'ORG'
    : s.kind === 'EVENT'
      ? `EVENT:${encodeURIComponent(s.eventId)}`
      : `SCHOOL:${encodeURIComponent(s.schoolName)}`

/** Collision-free identity key covering memberId, role, and operational scope for privilege-boundary resets. */
export function sessionIdentityKey(user: Pick<SignedInUserSnapshot, 'memberId' | 'role' | 'scope'>): string {
  return `${encodeURIComponent(user.memberId)}|${encodeURIComponent(user.role)}|${user.scope.map(scopeToken).join(',')}`
}

/** Reactive hook so components re-render immediately when the session or view-as changes. */
export function useSignedInUser(): SignedInUserSnapshot {
  return useSyncExternalStore(subscribeSession, getSignedInUserSnapshot, getSignedInUserSnapshot)
}
