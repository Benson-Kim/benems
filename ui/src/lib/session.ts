import { useSyncExternalStore } from 'react'
import type { DutyScope } from './missionTypes'
import { isApiMode, isServerApiMode } from './apiMode'
import { UserFacingError } from './errors'
import { roleNames } from './roleDefinitions'
import type { AccessPlace, ScopeKind } from './scopeKinds'

export interface ViewAs {
  role: string
  scope: DutyScope[]
}

/** One live grant of the signed-in person, as something they can choose to work under. */
export interface ClientGrant extends AccessPlace {
  readonly id: string
  readonly role: string
  /** The registered place, for example a committee's id; null for the whole organization. */
  readonly scopeId: string | null
  /** What the session may show under it, narrowed to the places this app knows. */
  readonly scope: readonly DutyScope[]
  readonly hasSafeguardingGrant: boolean
  readonly expiresAt: string | null
}

export type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated'

export interface SignedInUserSnapshot {
  readonly authStatus: AuthStatus
  readonly authenticated: boolean
  readonly memberId: string
  /** The server's id for the account (sign-in record), distinct from the team member id; empty in mock mode. */
  readonly accountId: string
  readonly name: string
  readonly initials: string
  readonly role: string
  readonly scope: readonly DutyScope[]
  readonly grantExpiresAt: string | null
  /** The server refuses most requests until this account sets up a second factor. */
  readonly mustEnrollMfa: boolean
  /** This account must set up a passkey; an authenticator app alone does not satisfy the server. */
  readonly requiresPasskey: boolean
  /** The grant in use carries safeguarding access; the server still decides each record. */
  readonly hasSafeguardingGrant: boolean
  /** The server's id of the grant this session works under, named on every request; null when there is none. */
  readonly activeGrantId: string | null
  /** Every live grant this person can work under, the one in use included. */
  readonly grants: readonly ClientGrant[]
  /** The grant they were working under has ended, so the session moved to another one. */
  readonly accessReplaced: boolean
  /** Increases on every sign-in, sign-out and identity change, so listeners can never miss a session boundary. */
  readonly sessionEpoch: number
}

/** Identity handed over by an authentication flow (or a test) when a session starts. */
export interface SessionIdentity {
  memberId: string
  accountId?: string
  name: string
  initials: string
  role: string
  scope: readonly DutyScope[]
  grantExpiresAt?: string | null
  /** The server refuses most requests until this account sets up two-step verification. */
  mustEnrollMfa?: boolean
  requiresPasskey?: boolean
  hasSafeguardingGrant?: boolean
  activeGrantId?: string | null
  grants?: readonly ClientGrant[]
  accessReplaced?: boolean
}

const storageKey = 'benems.mock.viewAs'
const NON_ORG_ROLES = new Set(['Graduate', 'School representative'])
const systemAdmin: ViewAs = { role: 'System Admin', scope: [Object.freeze({ kind: 'ORGANIZATION' as const })] }

/** The mock view-as switcher and the default demo identity exist only in local development and tests, never against the real server. */
const isDevOrTest = (): boolean => Boolean(import.meta.env.DEV) || import.meta.env.MODE === 'test'
const usesDevIdentity = (): boolean => isDevOrTest() && !isServerApiMode

/**
 * Stored in place of a role after sign-out. Removing the key instead would let another tab read
 * "nothing stored" and fall back to the demo System Admin.
 */
const SIGNED_OUT_MARKER = JSON.stringify({ authenticated: false })
const isSignedOutMarker = (value: unknown): boolean =>
  typeof value === 'object' && value !== null && (value as { authenticated?: unknown }).authenticated === false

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

/** Nothing stored opens the demo as System Admin; a stored value that does not parse signs out rather than granting the widest role. */
function parseViewAs(raw: string | null): ViewAs | 'signed-out' {
  if (raw === null) return systemAdmin
  try {
    const parsed: unknown = JSON.parse(raw)
    if (isSignedOutMarker(parsed)) return 'signed-out'
    if (isValidViewAs(parsed)) return { role: parsed.role, scope: sanitizeScopes(parsed.scope) }
  } catch {
    return 'signed-out'
  }
  return 'signed-out'
}

function readViewAs(): ViewAs | 'signed-out' {
  try {
    return parseViewAs(localStorage.getItem(storageKey))
  } catch {
    return systemAdmin
  }
}

function writeViewAs(value: string) {
  try {
    localStorage.setItem(storageKey, value)
  } catch {
    // Ignore storage errors (private browsing, quota).
  }
}

const listeners = new Set<() => void>()

const identityFor = (role: string) =>
  role === 'Graduate' || role === 'Selected graduate facilitator'
    ? { memberId: 'TM-04', name: 'Grace Njeri', initials: 'GN' }
    : { memberId: 'VOL-001', name: 'Grace Wanjiku', initials: 'GW' }

let epoch = 0
const NO_GRANTS: readonly ClientGrant[] = Object.freeze([])

const anonymous = (authStatus: 'loading' | 'unauthenticated'): SignedInUserSnapshot =>
  Object.freeze({
    authStatus,
    authenticated: false,
    memberId: '',
    accountId: '',
    name: '',
    initials: '',
    role: '',
    scope: Object.freeze([]) as readonly DutyScope[],
    grantExpiresAt: null,
    mustEnrollMfa: false,
    requiresPasskey: false,
    hasSafeguardingGrant: false,
    activeGrantId: null,
    grants: NO_GRANTS,
    accessReplaced: false,
    sessionEpoch: epoch,
  })

const devSnapshot = (view: ViewAs): SignedInUserSnapshot =>
  Object.freeze({
    authStatus: 'authenticated' as const,
    authenticated: true,
    accountId: '',
    ...identityFor(view.role),
    role: view.role,
    scope: view.scope,
    grantExpiresAt: null,
    mustEnrollMfa: false,
    requiresPasskey: false,
    hasSafeguardingGrant: false,
    activeGrantId: null,
    grants: NO_GRANTS,
    accessReplaced: false,
    sessionEpoch: epoch,
  })

function initialSnapshot(): SignedInUserSnapshot {
  if (!usesDevIdentity()) return anonymous('loading')
  const view = readViewAs()
  return view === 'signed-out' ? anonymous('unauthenticated') : devSnapshot(view)
}

let snapshot: SignedInUserSnapshot = initialSnapshot()

const scopesEqual = (a: readonly DutyScope[], b: readonly DutyScope[]): boolean =>
  a.length === b.length &&
  a.every((left, i) => {
    const right = b[i]
    if (left.kind !== right.kind) return false
    if (left.kind === 'EVENT' && right.kind === 'EVENT') return left.eventId === right.eventId
    if (left.kind === 'SCHOOL' && right.kind === 'SCHOOL') return left.schoolName === right.schoolName
    return true
  })

/** Whether two lists offer the same access. Both come from one parser, so equal grants read the same. */
const sameGrants = (a: readonly ClientGrant[], b: readonly ClientGrant[]): boolean => JSON.stringify(a) === JSON.stringify(b)

const snapshotsEqual = (a: SignedInUserSnapshot, b: SignedInUserSnapshot): boolean =>
  a.authStatus === b.authStatus &&
  a.authenticated === b.authenticated &&
  a.memberId === b.memberId &&
  a.accountId === b.accountId &&
  a.name === b.name &&
  a.initials === b.initials &&
  a.role === b.role &&
  a.grantExpiresAt === b.grantExpiresAt &&
  a.mustEnrollMfa === b.mustEnrollMfa &&
  a.requiresPasskey === b.requiresPasskey &&
  a.hasSafeguardingGrant === b.hasSafeguardingGrant &&
  a.activeGrantId === b.activeGrantId &&
  a.accessReplaced === b.accessReplaced &&
  sameGrants(a.grants, b.grants) &&
  scopesEqual(a.scope, b.scope)

/** `force` marks a session boundary (sign-in, sign-out): listeners run even when the identity looks unchanged. */
const commit = (next: SignedInUserSnapshot, force = false) => {
  if (!force && snapshotsEqual(snapshot, next)) return
  epoch += 1
  snapshot = Object.freeze({ ...next, sessionEpoch: epoch })
  for (const listener of [...listeners]) listener()
}

const signedOut = () => anonymous('unauthenticated')

/** Written with a new value on every sign-out so other tabs always receive a storage event. */
const signOutBroadcastKey = 'benems.session.signedOut'

if (typeof window !== 'undefined') {
  window.addEventListener('storage', (event) => {
    if (event.key === signOutBroadcastKey && event.newValue !== null) {
      commit(signedOut(), true)
      return
    }
    if (!usesDevIdentity() || (event.key !== null && event.key !== storageKey)) return
    // Storage cleared, or a sign-out in another tab: sign out here too, never fall back to a role
    const view = event.key === null || event.newValue === null ? 'signed-out' : parseViewAs(event.newValue)
    if (view === 'signed-out') {
      if (snapshot.authenticated) commit(signedOut(), true)
      return
    }
    // A view-as change in another tab must never sign this tab back in
    if (!snapshot.authenticated) return
    commit(devSnapshot(view))
  })
}

export const signedInUser = {
  get authStatus(): AuthStatus {
    return snapshot.authStatus
  },
  get sessionEpoch() {
    return snapshot.sessionEpoch
  },
  get authenticated() {
    return snapshot.authenticated
  },
  get memberId() {
    return snapshot.memberId
  },
  get accountId() {
    return snapshot.accountId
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
  get mustEnrollMfa() {
    return snapshot.mustEnrollMfa
  },
  get requiresPasskey() {
    return snapshot.requiresPasskey
  },
  get hasSafeguardingGrant() {
    return snapshot.hasSafeguardingGrant
  },
  get activeGrantId(): string | null {
    return snapshot.activeGrantId
  },
  get grants(): readonly ClientGrant[] {
    return snapshot.grants
  },
}

/** Development and test only: switch the mock identity's role and scope (null restores the demo default). */
export function setViewAs(next: ViewAs | null) {
  if (!usesDevIdentity()) {
    throw new UserFacingError('Switching roles is only available in local development.')
  }
  const validated = next && isValidViewAs(next) ? { role: next.role, scope: sanitizeScopes(next.scope) } : systemAdmin
  writeViewAs(JSON.stringify(validated))
  commit(devSnapshot(validated))
}

/** Starts a session for an identity returned by the authentication flow. */
export function signInSession(identity: SessionIdentity) {
  const role = typeof identity.role === 'string' ? identity.role : ''
  const accountId = typeof identity.accountId === 'string' ? identity.accountId.trim() : ''
  // Invited people and the first administrator have an account before any team member record
  const memberId = (typeof identity.memberId === 'string' ? identity.memberId.trim() : '') || accountId
  if (!memberId || !(roleNames as readonly string[]).includes(role)) {
    throw new UserFacingError('This account could not be signed in.')
  }
  const candidate = { role, scope: [...(identity.scope ?? [])] }
  if (!isValidViewAs(candidate)) throw new UserFacingError('This account has an invalid access scope.')
  const grantExpiresAt = identity.grantExpiresAt ?? null
  if (grantExpiresAt !== null && Number.isNaN(Date.parse(grantExpiresAt))) {
    throw new UserFacingError('This account has an invalid access grant.')
  }
  const scope = sanitizeScopes(candidate.scope)
  if (usesDevIdentity()) writeViewAs(JSON.stringify({ role, scope }))
  commit(
    {
      authStatus: 'authenticated',
      authenticated: true,
      memberId,
      accountId,
      name: typeof identity.name === 'string' ? identity.name.trim() : '',
      initials: typeof identity.initials === 'string' ? identity.initials.trim() : '',
      role,
      scope,
      grantExpiresAt,
      mustEnrollMfa: identity.mustEnrollMfa === true,
      requiresPasskey: identity.requiresPasskey === true,
      hasSafeguardingGrant: identity.hasSafeguardingGrant === true,
      activeGrantId: identity.activeGrantId ?? null,
      grants: Object.freeze([...(identity.grants ?? [])]),
      accessReplaced: identity.accessReplaced === true,
      sessionEpoch: epoch,
    },
    true,
  )
}

/**
 * Replaces the list of access to choose from. The epoch stays: nothing read so far depends on this
 * list, and a new epoch would empty the record stores without anything loading them again.
 */
export function setGrants(grants: readonly ClientGrant[]) {
  if (!snapshot.authenticated || sameGrants(grants, snapshot.grants)) return
  snapshot = Object.freeze({ ...snapshot, grants: Object.freeze([...grants]) })
  for (const listener of [...listeners]) listener()
}

/**
 * Moves this tab to another of the person's grants. A session boundary: whatever was read or is still being read
 * under the previous one is dropped. Call `switchTabCompartment`, which also keeps the choice for a reload.
 */
export function workUnderGrant(grant: ClientGrant) {
  if (!snapshot.authenticated) return
  commit(
    {
      ...snapshot,
      role: grant.role,
      scope: sanitizeScopes(grant.scope),
      grantExpiresAt: grant.expiresAt,
      hasSafeguardingGrant: grant.hasSafeguardingGrant,
      activeGrantId: grant.id,
      accessReplaced: false,
    },
    true,
  )
}

/** While the server session is being checked: nothing is shown and nothing is fetched. */
export function setSessionLoading() {
  commit(anonymous('loading'))
}

/** The server has no session for this browser. */
export function setSessionUnauthenticated() {
  commit(signedOut())
}

/** What kind of place the access in use opens. `scope` names a retreat's event, so it cannot tell a part of an event from the whole. */
export const activeScopeKind = (user: Pick<SignedInUserSnapshot, 'grants' | 'activeGrantId'>): ScopeKind | undefined =>
  user.grants.find((grant) => grant.id === user.activeGrantId)?.scopeType

/** Development and test only: the demo identity the mock sign-in pages start. */
export function devSessionIdentity(): SessionIdentity {
  if (!isDevOrTest()) {
    throw new UserFacingError('Sign-in is not connected to the server yet.')
  }
  const stored = readViewAs()
  const view = stored === 'signed-out' ? systemAdmin : stored
  return { ...identityFor(view.role), role: view.role, scope: view.scope, grantExpiresAt: null }
}

/**
 * Per-person data cached in this browser. Against a server every benems.* entry is a cache of
 * someone's records; in mock mode localStorage is the demo database itself and stays.
 */
function clearPersonalStorage() {
  const sweep = (store: Storage, keep: (key: string) => boolean) => {
    const doomed: string[] = []
    for (let i = 0; i < store.length; i += 1) {
      const key = store.key(i)
      if (key !== null && key.startsWith('benems.') && !keep(key)) doomed.push(key)
    }
    for (const key of doomed) store.removeItem(key)
  }
  try {
    sweep(sessionStorage, () => false)
  } catch {
    // Storage may be unavailable (private browsing, tests).
  }
  if (!isApiMode) return
  try {
    sweep(localStorage, (key) => key === signOutBroadcastKey)
  } catch {
    // Storage may be unavailable (private browsing, tests).
  }
}

/** Ends the session: clears identity, role, scope and grant. It never falls back to another role. */
export function signOutSession() {
  clearPersonalStorage()
  if (usesDevIdentity()) writeViewAs(SIGNED_OUT_MARKER)
  try {
    localStorage.setItem(signOutBroadcastKey, `${Date.now()}-${epoch + 1}`)
  } catch {
    // Ignore storage errors (private browsing, quota).
  }
  commit(signedOut(), true)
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

/** Collision-free identity key covering memberId, role, operational scope and the grant in use for privilege-boundary resets. */
export function sessionIdentityKey(
  user: Pick<SignedInUserSnapshot, 'memberId' | 'role' | 'scope'> & Partial<Pick<SignedInUserSnapshot, 'authenticated' | 'mustEnrollMfa' | 'activeGrantId'>>,
): string {
  const state = user.authenticated === false ? 'out' : user.mustEnrollMfa === true ? 'enrol' : 'in'
  return `${state}|${encodeURIComponent(user.memberId)}|${encodeURIComponent(user.role)}|${user.scope.map(scopeToken).join(',')}|${encodeURIComponent(user.activeGrantId ?? '')}`
}

/** Whether this person holds access other than the one in use. */
export const canSwitchAccess = (user: Pick<SignedInUserSnapshot, 'grants' | 'activeGrantId'>): boolean =>
  user.grants.some((choice) => choice.id !== user.activeGrantId)

/** Reactive hook so components re-render immediately when the session or view-as changes. */
export function useSignedInUser(): SignedInUserSnapshot {
  return useSyncExternalStore(subscribeSession, getSignedInUserSnapshot, getSignedInUserSnapshot)
}
