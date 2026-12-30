import { apiBaseUrl, apiFetch, isServerApiMode, notifyMfaEnrollmentRequired, registerAccessEndedHandler, type RawApiResponse } from './apiClient'
import { asRecord, classifyAuthResponse, failure, HIDDEN_CHARACTERS, isAccountId, isOk, items, json, pendingMfaTypes, str, text } from './authHttp'
import { chosenAccess, forgetChosenAccess, rememberChosenAccess } from './chosenAccess'
import { deviceName } from './deviceName'
import { StepUpRequiredError, UserFacingError } from './errors'
import { assertAllowed } from './permissions'
import { newIdempotencyKey } from './idempotency'
import { createPasskey, getPasskey } from './webauthn'
import type { DutyScope } from './missionTypes'
import { roleNames } from './roleDefinitions'
import { SCOPE_KINDS, type ScopeKind } from './scopeKinds'
import {
  devSessionIdentity,
  setGrants,
  setSessionLoading,
  setSessionUnauthenticated,
  signedInUser,
  signInSession,
  signOutSession,
  subscribeSession,
  type ClientGrant,
  type SessionIdentity,
} from './session'

export { classifyAuthResponse, type AuthOutcome } from './authHttp'

/** Every auth path below is relative to this base (the API root, `/api/v1`). */
export const AUTH_API_BASE = apiBaseUrl

export const AUTH_PATHS = {
  config: '/config',
  session: '/auth/session',
  login: '/auth/login',
  mfaAuthenticate: '/auth/2fa/authenticate',
  mfaReauthenticate: '/auth/2fa/reauthenticate',
  reauthenticate: '/auth/reauthenticate',
  passkeyLogin: '/auth/webauthn/login',
  passkeyAuthenticate: '/auth/webauthn/authenticate',
  passkeyReauthenticate: '/auth/webauthn/reauthenticate',
  me: '/me',
  acceptInvitation: '/invitations/accept',
  authenticators: '/account/authenticators',
  totp: '/account/authenticators/totp',
  recoveryCodes: '/account/authenticators/recovery-codes',
  passkeys: '/account/authenticators/webauthn',
  stepUp: '/auth/step-up',
  sessions: '/sessions',
  revokeOtherSessions: '/sessions/revoke-others',
  mfaRecovery: '/mfa-recovery',
  accessRequests: '/access-requests',
  myAccessRequests: '/me/access-requests',
  passwordResetRequest: '/auth/password/request',
  passwordReset: '/auth/password/reset',
} as const

/** One message for every sign-in refusal, so the form cannot be used to find out which emails have accounts. */
export const LOGIN_REFUSED = 'Invalid email or password.'
/** One message for every invitation refusal: bad, expired and used links all read the same. */
export const INVITATION_REFUSED = 'This invitation link is invalid or has expired.'
/** The server counts tries before it reads the link, so this holds for any link. */
export const INVITATION_LIMITED = 'Too many attempts from this network. Wait and try again. You do not need a new invitation because of this.'

export const STEP_UP_WINDOW_MINUTES = 5
export const MIN_PASSWORD_LENGTH = 12

export type MfaCodeKind = 'totp' | 'recovery'
export interface MfaCode {
  kind: MfaCodeKind
  code: string
}
/** A recovery code only signs in; the server never takes one as proof for an open session. */
export interface TotpCode extends MfaCode {
  kind: 'totp'
}

/** `types` are the second factors the server offers for this sign-in, for example `totp` and `webauthn`. */
export type LoginResult = { kind: 'authenticated'; identity: SessionIdentity } | { kind: 'mfa_required'; types: readonly string[] }

export interface SignInMethods {
  hasApp: boolean
  passkeys: string[]
  /** Null when no recovery codes were ever made. */
  codesLeft: number | null
}

export interface TotpSetup {
  active: boolean
  secret: string | null
  otpauthUrl: string | null
}

export interface ActiveSession {
  id: string
  device: string
  createdAt: string
  lastSeenAt: string
  expiresAt: string
  privileged: boolean
  current: boolean
  stepUpVerifiedAt: string | null
}

/** Opened by one administrator for another account, approved or rejected by a second administrator. */
export interface MfaRecoveryRequest {
  id: string
  userId: string
  requestedById: string
  approvedById: string | null
  status: string
  reason: string
  createdAt: string
  expiresAt: string
  decidedAt: string | null
  completedAt: string | null
}

export interface AcceptedInvitation {
  email: string
  mustEnrollMfa: boolean
  /** Set when accepting also signed the person in. */
  identity: SessionIdentity | null
}

export type AccessRequestKind = 'access' | 'renewal'

export interface AccessRequestInput {
  kind: AccessRequestKind
  reason: string
  path: string
  refusal: string
}

export type AccessRequestStatus = 'submitted' | 'resolved' | 'declined'
export type AccessDecision = 'resolve' | 'decline'

/** A person's request for access; reason, path and refusal are their own words, shown only as text. */
export interface AccessRequest {
  id: string
  requesterId: string
  requesterName: string
  requesterEmail: string
  kind: AccessRequestKind
  reason: string
  path: string
  refusal: string
  status: AccessRequestStatus | 'unknown'
  decidedById: string | null
  decisionNote: string
  createdAt: string
  decidedAt: string | null
}

export const MIN_DECISION_NOTE = 3
export const MAX_DECISION_NOTE = 1000

export function decisionNoteProblem(note: string): string | null {
  const text = note.trim()
  if (text.length < MIN_DECISION_NOTE) return 'Add a short note for the requester (at least 3 characters).'
  if (text.length > MAX_DECISION_NOTE) return 'Keep the note to 1000 characters or fewer.'
  return null
}

export interface AccessRequestReceipt {
  id: string
  status: 'submitted'
}

const MIN_ACCESS_REASON = 10
const MAX_ACCESS_REASON = 1000
const MAX_ACCESS_REFUSAL = 500
const MAX_ACCESS_PATH = 512
const ACCESS_ALREADY_DECIDED = 'Someone has already decided this request. The list has been refreshed.'
const DUPLICATE_ACCESS_REQUEST = 'You already have an open request for this page. An access administrator will review it.'

/** The page a request is about: an app path the server accepts, never another origin. */
// The characters the server accepts in a request path; anything else (or a second slash or backslash after the first) is sent as "/"
const REQUEST_PATH = /^\/(?![/\\])[A-Za-z0-9\-._~%!$&'()*+,;=:@/?#]*$/

function requestPath(raw: string): string {
  const path = raw.trim()
  return REQUEST_PATH.test(path) && path.length <= MAX_ACCESS_PATH ? path : '/'
}

/** The token was refused; a password the server will not accept is a UserFacingError, so the link stays usable. */
export class InvitationError extends UserFacingError {
  constructor() {
    super(INVITATION_REFUSED)
  }
}

/** The server's reasons a password was refused, joined for the person to read; null when it gave none. */
function passwordGuidance(raw: unknown): string | null {
  const list = Array.isArray(raw) ? raw : [raw]
  const messages = list.map((m) => str(typeof m === 'string' ? m : asRecord(m).message)).filter((m): m is string => m !== null)
  return messages.length > 0 ? messages.join(' ') : null
}

/** One message for every reset refusal: bad, expired, used or rate-limited links all read the same. */
export const RESET_REFUSED = 'This password reset link is invalid or has expired. Ask for a new one.'

export class ResetLinkError extends UserFacingError {
  constructor() {
    super(RESET_REFUSED)
  }
}

const RESET_KEY_PATTERN = /^[A-Za-z0-9._~:-]{1,256}$/

export const isWellFormedResetKey = (key: string): boolean => RESET_KEY_PATTERN.test(key.trim())

export const MIN_INVITATION_TOKEN_LENGTH = 16
export const MAX_INVITATION_TOKEN_LENGTH = 128
const INVITATION_TOKEN_RE = new RegExp(`^[A-Za-z0-9._~-]{${MIN_INVITATION_TOKEN_LENGTH},${MAX_INVITATION_TOKEN_LENGTH}}$`)

export function isWellFormedInvitationToken(token: string): boolean {
  return INVITATION_TOKEN_RE.test(token.trim())
}

/** Waiting for /me at start-up: short, because nothing renders until it answers. */
export const RESTORE_TIMEOUT_MS = 10_000

/** `unreachable`: the server has not said whether there is a session, so nobody may be shown as signed out. */
export type RestoredSession = 'signed_in' | 'signed_out' | 'unreachable'

const SAYS_NOTHING_ABOUT_THE_SESSION: ReadonlySet<number> = new Set([408, 429])

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const TOTP_RE = /^\d{6}$/
const RECOVERY_RE = /^[A-Za-z0-9]{4,12}(?:-[A-Za-z0-9]{4,12}){0,3}$/

export function mfaCodeProblem({ kind, code }: MfaCode): string | null {
  const value = code.trim()
  if (kind === 'totp') return TOTP_RE.test(value) ? null : 'Enter the 6-digit code from your authenticator app.'
  return RECOVERY_RE.test(value) ? null : 'Enter one of your recovery codes, for example ABCD-EFGH.'
}

const codeRefused = (kind: MfaCodeKind) =>
  kind === 'recovery'
    ? 'That recovery code was not accepted. Each code works once, and only the newest set works.'
    : 'That code did not match. Check your authenticator app and try again.'

export const emailProblem = (email: string) => (EMAIL_RE.test(email.trim()) ? null : 'Enter a valid email address.')

export const recoveryReasonProblem = (reason: string) =>
  reason.trim().length >= 10 ? null : 'Say what happened and give a phone number officers can call.'

export const passwordProblem = (password: string) =>
  password.trim().length >= MIN_PASSWORD_LENGTH ? null : `Use at least ${MIN_PASSWORD_LENGTH} characters, not counting spaces at the ends.`

const initialsOf = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? '')
    .join('')

const NON_ORG_ROLES = new Set(['Graduate', 'School representative'])

/** Records name their event by id and their school by name, so each kind of scope is read the way it is compared. */
function grantScope(grant: Record<string, unknown>): DutyScope | null {
  if (grant.scope_type === 'ORGANIZATION') return { kind: 'ORGANIZATION' }
  if (grant.scope_type === 'EVENT') {
    const eventId = str(grant.scope_id) ?? str(grant.scope_ref)
    return eventId ? { kind: 'EVENT', eventId } : null
  }
  if (grant.scope_type === 'SCHOOL') {
    const schoolName = str(grant.scope_ref) ?? str(grant.scope_id)
    return schoolName ? { kind: 'SCHOOL', schoolName } : null
  }
  if (grant.scope_type === 'RETREAT_DAY' || grant.scope_type === 'RETREAT_SESSION') {
    // Shown under the retreat's event; the server still decides what the retreat grant allows
    const eventId = str(grant.parent_event_id) ?? str(grant.parent_event_ref)
    return eventId ? { kind: 'EVENT', eventId } : null
  }
  return null
}

/** Nobody works across the whole organization as a graduate or a school's representative. */
const scopesOf = (grant: Record<string, unknown>, role: string): DutyScope[] => {
  const scope = grantScope(grant)
  return scope === null || (NON_ORG_ROLES.has(role) && scope.kind === 'ORGANIZATION') ? [] : [scope]
}

const parseTime = (value: unknown): number => (typeof value === 'string' ? Date.parse(value) : NaN)

/** Started (no start, or a start not after now) and not yet ended. Unreadable dates never count. */
function grantIsCurrent(grant: Record<string, unknown>, now: number): boolean {
  if (grant.revoked_at) return false
  if (grant.valid_from !== null && grant.valid_from !== undefined) {
    const from = parseTime(grant.valid_from)
    if (Number.isNaN(from) || from > now) return false
  }
  if (grant.valid_until === null || grant.valid_until === undefined) return true
  const until = parseTime(grant.valid_until)
  return !Number.isNaN(until) && until > now
}

/** The live grant as something to choose; null for a role or kind of scope this version cannot open. */
function toClientGrant(grant: Record<string, unknown>): ClientGrant | null {
  const id = str(grant.id)
  const role = str(grant.role)
  const scopeType = SCOPE_KINDS.find((kind) => kind === grant.scope_type) as ScopeKind | undefined
  if (!id || !role || !scopeType || !(roleNames as readonly string[]).includes(role)) return null
  return {
    id,
    role,
    scopeType,
    scopeId: str(grant.scope_id),
    scope: scopesOf(grant, role),
    scopeRef: text(grant.scope_ref),
    parentEventRef: text(grant.parent_event_ref),
    includeDescendants: grant.include_descendants === true,
    hasSafeguardingGrant: grant.has_safeguarding_grant === true,
    expiresAt: str(grant.valid_until),
  }
}

/**
 * The session works under one grant, the one its requests name to the server: `wanted` while it is
 * live, otherwise the primary grant (the server's earliest live grant, or the first live one from a
 * server that does not name it).
 * Role, scope, safeguarding access and expiry are all that grant's, since the server counts no other.
 * With no live grant but a lapsed one, the session keeps that role with no scope and the lapsed
 * expiry, so the person stays signed in and can ask for renewal.
 */
function identityFromGrants(body: Record<string, unknown>, now: number, wanted: string | null): SessionIdentity {
  const accountId = str(body.id) ?? ''
  const memberId = str(body.member_id) ?? str(body.id)
  const name = str(body.display_name) ?? str(body.email)
  const grants = (Array.isArray(body.grants) ? body.grants : []).map(asRecord)
  const live = grants.filter((g) => grantIsCurrent(g, now))
  const primaryId = body.primary_grant_id
  const fallback = primaryId === undefined ? live[0] : primaryId === null ? undefined : (live.find((g) => g.id === primaryId) ?? live[0])
  const primary = (wanted === null ? undefined : live.find((g) => g.id === wanted)) ?? fallback
  const flags = {
    accountId,
    mustEnrollMfa: body.must_enroll_mfa === true,
    requiresPasskey: body.requires_passkey === true,
    hasSafeguardingGrant: primary?.has_safeguarding_grant === true,
    activeGrantId: str(primary?.id),
    grants: live.map(toClientGrant).filter((c): c is ClientGrant => c !== null),
    accessReplaced: wanted !== null && primary !== undefined && primary.id !== wanted,
  }
  const role = str(primary?.role)
  if (memberId && name && !role) {
    const lapsed = grants
      .filter((g) => !g.revoked_at && str(g.role) && parseTime(g.valid_until) <= now)
      .sort((a, b) => parseTime(b.valid_until) - parseTime(a.valid_until))[0]
    if (lapsed) {
      return { memberId, name, initials: initialsOf(name), role: str(lapsed.role) ?? '', scope: [], grantExpiresAt: String(lapsed.valid_until), ...flags }
    }
  }
  if (!primary || !memberId || !name || !role) {
    throw new UserFacingError('Your account has no active access. Ask an administrator to grant it.')
  }
  return {
    memberId,
    name,
    initials: initialsOf(name),
    role,
    scope: scopesOf(primary, role),
    grantExpiresAt: str(primary.valid_until),
    ...flags,
  }
}

/** Reads the signed-in identity from GET /me: the server's grants list, or a flat identity in tests and mock mode. */
export function parseIdentity(raw: unknown, now: number = Date.now(), wanted: string | null = null): SessionIdentity {
  const body = asRecord(raw)
  if (Array.isArray(body.grants)) return identityFromGrants(body, now, wanted)
  const source = body.identity !== undefined ? asRecord(body.identity) : body
  const memberId = str(source.memberId) ?? str(source.member_id)
  const name = str(source.name)
  const role = str(source.role)
  const scope = source.scope
  const grant = source.grantExpiresAt ?? source.grant_expires_at ?? null
  if (!memberId || !name || !role || !Array.isArray(scope) || (grant !== null && typeof grant !== 'string')) {
    throw new UserFacingError('The server returned an account this app cannot read. Try signing in again.')
  }
  return {
    memberId,
    name,
    initials: str(source.initials) ?? initialsOf(name),
    role,
    scope: scope as DutyScope[],
    grantExpiresAt: grant,
    mustEnrollMfa: source.mustEnrollMfa === true || source.must_enroll_mfa === true,
  }
}

const ACCESS_STATUSES: readonly string[] = ['submitted', 'resolved', 'declined']

function toAccessRequest(raw: unknown): AccessRequest {
  const r = asRecord(raw)
  const id = str(r.id)
  if (!id) throw new UserFacingError('The server returned an access request this app cannot read.')
  const status = str(r.status) ?? ''
  return {
    id,
    requesterId: str(r.requester_id) ?? '',
    requesterName: text(r.requester_name),
    requesterEmail: text(r.requester_email),
    kind: r.kind === 'renewal' ? 'renewal' : 'access',
    reason: text(r.reason),
    path: text(r.path),
    refusal: text(r.refusal),
    status: ACCESS_STATUSES.includes(status) ? (status as AccessRequestStatus) : 'unknown',
    decidedById: str(r.decided_by_id),
    decisionNote: text(r.decision_note),
    createdAt: str(r.created_at) ?? '',
    decidedAt: str(r.decided_at),
  }
}

function toRecoveryRequest(raw: unknown): MfaRecoveryRequest {
  const r = asRecord(raw)
  const id = str(r.id)
  if (!id) throw new UserFacingError('The server returned a recovery request this app cannot read.')
  return {
    id,
    userId: str(r.user_id) ?? '',
    requestedById: str(r.requested_by_id) ?? '',
    approvedById: str(r.approved_by_id),
    status: str(r.status) ?? 'unknown',
    reason: typeof r.reason === 'string' ? r.reason : '',
    createdAt: str(r.created_at) ?? '',
    expiresAt: str(r.expires_at) ?? '',
    decidedAt: str(r.decided_at),
    completedAt: str(r.completed_at),
  }
}

/** Mock secrets and codes derived from a seed, so they repeat for the same account. */
function derived(seed: string, length: number, alphabet: string): string {
  let hash = 2166136261
  for (let i = 0; i < seed.length; i++) hash = Math.imul(hash ^ seed.charCodeAt(i), 16777619) >>> 0
  let out = ''
  while (out.length < length) {
    hash = Math.imul(hash ^ (hash >>> 15), 2246822507) >>> 0
    hash = Math.imul(hash ^ (hash >>> 13), 3266489909) >>> 0
    hash = (hash ^ (hash >>> 16)) >>> 0
    out += alphabet[hash % alphabet.length]
  }
  return out
}

/** Mock mode accepts any well-formed code except this one, so the wrong-code path can be exercised. */
export const MOCK_REJECTED_CODE = '000000'

const BASE32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'
const CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'

export interface AuthApiOptions {
  apiMode: boolean
  baseUrl: string
  now?: () => number
  /** Clears the step-up window whenever the signed-in identity changes. */
  clearOnSessionChange?: boolean
}

export function createAuthApi({ apiMode, baseUrl, now = Date.now, clearOnSessionChange = false }: AuthApiOptions) {
  const send = (path: string, init?: RequestInit, timeoutMs?: number) => apiFetch(baseUrl, path, init, timeoutMs)
  const call = (path: string, init?: RequestInit) => send(path, init)
  let stepUpUntil: number | null = null
  const usedInvitations = new Set<string>()
  const usedResetKeys = new Set<string>()
  let recoveryGeneration = 0
  let mockAccessRequests: AccessRequest[] = []
  const minutesAgo = (m: number) => new Date(now() - m * 60_000).toISOString()
  let mockSessions: ActiveSession[] = [
    { id: 'SES-CURRENT', device: 'This browser', createdAt: minutesAgo(30), lastSeenAt: minutesAgo(0), expiresAt: minutesAgo(-720), privileged: false, current: true, stepUpVerifiedAt: null },
    { id: 'SES-PHONE', device: 'Phone browser', createdAt: minutesAgo(600), lastSeenAt: minutesAgo(120), expiresAt: minutesAgo(-120), privileged: false, current: false, stepUpVerifiedAt: null },
    { id: 'SES-LAPTOP', device: 'Office laptop', createdAt: minutesAgo(2000), lastSeenAt: minutesAgo(1440), expiresAt: minutesAgo(-60), privileged: true, current: false, stepUpVerifiedAt: null },
  ]
  let mockRecoveries: MfaRecoveryRequest[] = []

  if (clearOnSessionChange) subscribeSession(() => (stepUpUntil = null))

  const checkCode = (input: MfaCode) => {
    const problem = mfaCodeProblem(input)
    if (problem) throw new UserFacingError(problem)
  }

  const fetchAccount = async (): Promise<{ identity: SessionIdentity; email: string } | null> => {
    const res = await call(AUTH_PATHS.me)
    if (res.status === 401) return null
    if (!isOk(res)) throw failure(res, 'Your account could not be loaded.')
    return { identity: parseIdentity(res.body, now()), email: (str(asRecord(res.body).email) ?? '').toLowerCase() }
  }

  const fetchMe = async (): Promise<SessionIdentity | null> => {
    if (!apiMode) {
      if (!signedInUser.authenticated) return null
      return { ...signedInUser, scope: [...signedInUser.scope] }
    }
    return (await fetchAccount())?.identity ?? null
  }

  /** Ends whatever server session this browser holds; a 401 means there was none. */
  const endServerSession = async (): Promise<void> => {
    const res = await call(AUTH_PATHS.session, { method: 'DELETE' })
    if (!isOk(res) && res.status !== 401) throw failure(res, 'The server could not end the session.')
  }

  const identityAfterAuth = async (): Promise<SessionIdentity> => {
    const identity = await fetchMe()
    if (!identity) throw new UserFacingError('Sign-in did not complete. Try again.')
    return identity
  }

  const recoveryCodesFor = (generation: number) =>
    Array.from({ length: 10 }, (_, i) => {
      const raw = derived(`${signedInUser.memberId}:${generation}:${i}`, 8, CODE_ALPHABET)
      return `${raw.slice(0, 4)}-${raw.slice(4)}`
    })

  const readCodes = (res: RawApiResponse): string[] => {
    const data = asRecord(asRecord(res.body).data)
    const codes = data.unused_codes ?? asRecord(res.body).codes
    if (!Array.isArray(codes) || !codes.every((c) => typeof c === 'string')) {
      throw new UserFacingError('The server returned recovery codes this app cannot read.')
    }
    return codes as string[]
  }

  /**
   * Opens the step-up window after a successful second-factor reauthentication, and returns when it
   * closes. While enrolment is unfinished the server refuses the window but accepts the
   * reauthentication itself as proof for enrolling, so no window opens and the result is null.
   */
  const confirmStepUp = async (): Promise<number | null> => {
    if (signedInUser.mustEnrollMfa) {
      stepUpUntil = null
      return stepUpUntil
    }
    const fallbackUntil = now() + STEP_UP_WINDOW_MINUTES * 60_000
    if (!apiMode) {
      stepUpUntil = fallbackUntil
      return stepUpUntil
    }
    const res = await call(AUTH_PATHS.stepUp, json('POST', {}))
    if (!isOk(res)) throw failure(res, 'The check could not be completed. Try again.')
    const until = Date.parse(str(asRecord(res.body).expires_at) ?? '')
    // The server clock may differ from this one; a time already past here means skew, not an instant expiry
    stepUpUntil = Number.isNaN(until) || until <= now() ? fallbackUntil : Math.min(until, fallbackUntil)
    return stepUpUntil
  }

  const mockRecovery = (id: string): MfaRecoveryRequest => {
    const found = mockRecoveries.find((r) => r.id === id)
    if (!found) throw new UserFacingError('This recovery request no longer exists.')
    if (found.status !== 'pending') throw new UserFacingError('This recovery request has already been decided.')
    if (found.requestedById === signedInUser.memberId) throw new UserFacingError('A second administrator must decide this request.')
    return found
  }

  const requireStepUpForMock = () => {
    if (!apiMode && (stepUpUntil === null || stepUpUntil <= now())) throw new StepUpRequiredError()
  }

  return {
    async login(email: string, password: string): Promise<LoginResult> {
      const problem = emailProblem(email) ?? (password ? null : 'Enter your password.')
      if (problem) throw new UserFacingError(problem)
      if (!apiMode) return { kind: 'mfa_required', types: ['totp', 'recovery_codes', 'webauthn'] }
      const typed = email.trim()
      const attempt = async (retried: boolean): Promise<LoginResult> => {
        const res = await call(AUTH_PATHS.login, json('POST', { email: typed, password }))
        const outcome = classifyAuthResponse(res)
        if (outcome === 'mfa_required') return { kind: 'mfa_required', types: pendingMfaTypes(res) }
        if (outcome === 'authenticated') return { kind: 'authenticated', identity: await identityAfterAuth() }
        if (outcome === 'conflict') {
          // This browser already holds a session. Reuse it only when it is the account just typed;
          // anyone else's (a sign-out that never reached the server, another tab) is ended first
          const existing = await fetchAccount()
          if (existing && existing.email === typed.toLowerCase()) return { kind: 'authenticated', identity: existing.identity }
          if (retried) throw new UserFacingError('Another account is still signed in on this browser. Sign out, then try again.')
          await endServerSession()
          return attempt(true)
        }
        if (res.status === 429) throw failure(res, LOGIN_REFUSED)
        if (res.status >= 500) throw failure(res, LOGIN_REFUSED)
        throw new UserFacingError(LOGIN_REFUSED)
      }
      return attempt(false)
    },

    async verifyMfa(input: MfaCode): Promise<SessionIdentity> {
      checkCode(input)
      if (!apiMode) {
        if (input.code.trim() === MOCK_REJECTED_CODE) throw new UserFacingError(codeRefused(input.kind))
        return devSessionIdentity()
      }
      const res = await call(AUTH_PATHS.mfaAuthenticate, json('POST', { code: input.code.trim() }))
      if (res.status === 400) throw new UserFacingError(codeRefused(input.kind))
      if (!isOk(res)) throw failure(res, 'The code could not be checked. Try again.')
      return identityAfterAuth()
    },

    /** The second step of a password sign-in, with a passkey instead of a code. */
    async verifyMfaWithPasskey(signal?: AbortSignal): Promise<SessionIdentity> {
      if (!apiMode) return devSessionIdentity()
      const options = await call(AUTH_PATHS.passkeyAuthenticate, { signal })
      if (!isOk(options)) throw failure(options, 'Passkey check is not available right now.')
      const credential = await getPasskey(options.body, signal)
      const res = await call(AUTH_PATHS.passkeyAuthenticate, { ...json('POST', { credential }), signal })
      if (res.status === 400 || res.status === 403) throw new UserFacingError('The passkey was not accepted.')
      if (!isOk(res)) throw failure(res, 'The passkey was not accepted.')
      return identityAfterAuth()
    },

    async loginWithPasskey(signal?: AbortSignal): Promise<SessionIdentity> {
      if (!apiMode) return devSessionIdentity()
      const options = await call(AUTH_PATHS.passkeyLogin, { signal })
      if (!isOk(options)) throw failure(options, 'Passkey sign-in is not available right now.')
      const credential = await getPasskey(options.body, signal)
      const res = await call(AUTH_PATHS.passkeyLogin, { ...json('POST', { credential }), signal })
      if (res.status === 400 || res.status === 401 || res.status === 403) throw new UserFacingError('The passkey was not accepted.')
      if (!isOk(res)) throw failure(res, 'The passkey was not accepted.')
      return identityAfterAuth()
    },

    fetchMe,

    async signOut(): Promise<void> {
      // Local first: a slow or offline server must not keep this tab signed in while the call waits
      stepUpUntil = null
      signOutSession()
      if (!apiMode) return
      const res = await call(AUTH_PATHS.session, { method: 'DELETE' })
      // The server confirms a sign-out with 401: the session is gone
      if (!isOk(res) && res.status !== 401) throw failure(res, 'The server could not end the session.')
    },

    /**
     * Re-reads the account after the grant in use ends: other grants may still be live, so the
     * server's current list decides what remains. Any failure leaves the lapsed session locked.
     */
    async refreshIdentity(): Promise<void> {
      if (!apiMode || !signedInUser.authenticated) return
      const res = await call(AUTH_PATHS.me)
      if (res.status === 401) {
        signOutSession()
        return
      }
      if (!isOk(res)) return
      const identity = parseIdentity(res.body, now(), signedInUser.activeGrantId)
      if (identity.memberId !== signedInUser.memberId) {
        signOutSession()
        return
      }
      const changed =
        identity.grantExpiresAt !== signedInUser.grantExpiresAt ||
        identity.role !== signedInUser.role ||
        (identity.activeGrantId ?? null) !== signedInUser.activeGrantId ||
        (identity.mustEnrollMfa === true) !== signedInUser.mustEnrollMfa ||
        (identity.requiresPasskey === true) !== signedInUser.requiresPasskey ||
        (identity.hasSafeguardingGrant === true) !== signedInUser.hasSafeguardingGrant ||
        JSON.stringify(identity.scope) !== JSON.stringify(signedInUser.scope)
      if (identity.accessReplaced) forgetChosenAccess()
      if (changed) signInSession(identity)
      else setGrants(identity.grants ?? [])
    },

    /**
     * Makes `grantId` the one this tab works under from its next page load on. The caller loads the
     * page anew, so nothing read under the previous grant stays in memory.
     */
    async chooseAccess(grantId: string): Promise<void> {
      const res = await call(AUTH_PATHS.me)
      if (res.status === 401) {
        signOutSession()
        throw new UserFacingError('Your session has expired. Sign in again to continue.')
      }
      if (!isOk(res)) throw failure(res, 'Your access could not be switched. Try again.')
      const { memberId, activeGrantId } = parseIdentity(res.body, now(), grantId)
      if (activeGrantId !== grantId) {
        throw new UserFacingError('That access has ended. Choose another one.')
      }
      if (!rememberChosenAccess(memberId, grantId)) {
        throw new UserFacingError('This browser does not let the app keep your choice. Allow site data for this app, then try again.')
      }
    },

    async restoreSession(): Promise<RestoredSession> {
      if (!apiMode) return signedInUser.authenticated ? 'signed_in' : 'signed_out'
      setSessionLoading()
      const res = await send(AUTH_PATHS.me, {}, RESTORE_TIMEOUT_MS).catch(() => null)
      if (!res || res.status >= 500 || SAYS_NOTHING_ABOUT_THE_SESSION.has(res.status)) return 'unreachable'
      try {
        if (isOk(res)) {
          const { memberId } = parseIdentity(res.body, now())
          const identity = parseIdentity(res.body, now(), chosenAccess(memberId))
          if (identity.activeGrantId !== chosenAccess(memberId)) forgetChosenAccess()
          signInSession(identity)
          if (identity.mustEnrollMfa) notifyMfaEnrollmentRequired()
          return 'signed_in'
        }
      } catch {
        // An identity that cannot be used: fail closed to the sign-in page.
      }
      setSessionUnauthenticated()
      return 'signed_out'
    },

    async acceptInvitation(token: string, password: string, displayName = ''): Promise<AcceptedInvitation> {
      const cleanToken = token.trim()
      if (!isWellFormedInvitationToken(cleanToken)) throw new InvitationError()
      const problem = passwordProblem(password)
      if (problem) throw new UserFacingError(problem)
      if (!apiMode) {
        if (usedInvitations.has(cleanToken)) throw new InvitationError()
        usedInvitations.add(cleanToken)
        return { email: 'invited@kenyahelp.org', mustEnrollMfa: true, identity: devSessionIdentity() }
      }
      const name = displayName.trim()
      const res = await call(AUTH_PATHS.acceptInvitation, json('POST', { token: cleanToken, password, ...(name ? { display_name: name } : {}) }))
      if (res.status >= 500) throw failure(res, INVITATION_REFUSED)
      if (res.status === 429) throw new UserFacingError(INVITATION_LIMITED)
      if (res.status === 400) {
        const guidance = passwordGuidance(asRecord(asRecord(asRecord(res.body).error).details).password)
        if (guidance) throw new UserFacingError(guidance)
      }
      if (!isOk(res)) throw new InvitationError()
      const body = asRecord(res.body)
      const invited = (str(body.email) ?? '').toLowerCase()
      const account = await fetchAccount().catch(() => null)
      // A session already open in this browser may be someone else's: never carry the invitee into it
      const identity = account && invited && account.email === invited ? account.identity : null
      return { email: str(body.email) ?? '', mustEnrollMfa: body.must_enroll_mfa === true, identity }
    },

    /** Asks for a link by email. The answer never says whether the address has an account, so nothing is returned. */
    async requestPasswordReset(email: string): Promise<void> {
      const problem = emailProblem(email)
      if (problem) throw new UserFacingError(problem)
      if (!apiMode) return
      const res = await call(AUTH_PATHS.passwordResetRequest, json('POST', { email: email.trim() }))
      if (!isOk(res)) throw failure(res, 'The link could not be requested. Try again.')
    },

    /**
     * Sets a new password from an emailed link. The server answers a successful reset either with
     * the session or with 401 and no error, meaning the password changed but no one is signed in.
     */
    async resetPassword(key: string, password: string): Promise<void> {
      const cleanKey = key.trim()
      if (!isWellFormedResetKey(cleanKey)) throw new ResetLinkError()
      const problem = passwordProblem(password)
      if (problem) throw new UserFacingError(problem)
      if (!apiMode) {
        if (usedResetKeys.has(cleanKey)) throw new ResetLinkError()
        usedResetKeys.add(cleanKey)
        return
      }
      const res = await call(AUTH_PATHS.passwordReset, json('POST', { key: cleanKey, password }))
      if (res.status >= 500) throw failure(res, RESET_REFUSED)
      const body = asRecord(res.body)
      const errors = Array.isArray(body.errors) ? body.errors.map(asRecord) : []
      const signedOutAfterReset = res.status === 401 && errors.length === 0 && asRecord(body.meta).is_authenticated === false
      if (isOk(res) || signedOutAfterReset) return
      // A password the server will not accept is the person's to fix; anything about the key reads the same
      const passwordMessages = res.status === 400 ? errors.filter((e) => e.param === 'password').map((e) => str(e.message)).filter((m): m is string => m !== null) : []
      if (passwordMessages.length > 0) throw new UserFacingError(passwordMessages.join(' '))
      throw new ResetLinkError()
    },

    /** Checks an emailed key before the person types a new password; only a 200 counts as usable. */
    async checkResetKey(key: string, signal?: AbortSignal): Promise<boolean> {
      const cleanKey = key.trim()
      if (!isWellFormedResetKey(cleanKey)) return false
      if (!apiMode) return !usedResetKeys.has(cleanKey)
      const res = await call(AUTH_PATHS.passwordReset, { headers: { 'X-Password-Reset-Key': cleanKey }, signal })
      if (res.status >= 500) throw failure(res, RESET_REFUSED)
      return isOk(res)
    },

    /** What this account can sign in with. */
    async getSignInMethods(): Promise<SignInMethods> {
      if (!apiMode) return { hasApp: false, passkeys: [], codesLeft: null }
      const res = await call(AUTH_PATHS.authenticators)
      if (!isOk(res)) throw failure(res, 'Your sign-in methods could not be loaded.')
      const { data } = asRecord(res.body)
      const rows = Array.isArray(data) ? data.map(asRecord) : []
      const left = rows.find((r) => r.type === 'recovery_codes')?.unused_code_count
      return {
        hasApp: rows.some((r) => r.type === 'totp'),
        passkeys: rows.flatMap((r) => (r.type === 'webauthn' ? [str(r.name) ?? 'Unnamed passkey'] : [])),
        codesLeft: typeof left === 'number' ? left : null,
      }
    },

    /** Each call makes a new secret on the server: call it only from an explicit click. */
    async getTotpSetup(): Promise<TotpSetup> {
      if (!apiMode) {
        const secret = derived(`totp:${signedInUser.memberId}`, 32, BASE32)
        const label = encodeURIComponent(`BeneMS:${signedInUser.name || signedInUser.memberId}`)
        return { active: false, secret, otpauthUrl: `otpauth://totp/${label}?secret=${secret}&issuer=BeneMS` }
      }
      const res = await call(AUTH_PATHS.totp)
      if (res.status === 404) {
        const meta = asRecord(asRecord(res.body).meta)
        const secret = str(meta.secret)
        const url = str(meta.totp_url)
        if (!secret || !url) throw new UserFacingError('Authenticator setup could not be loaded.')
        return { active: false, secret, otpauthUrl: url }
      }
      if (isOk(res)) return { active: true, secret: null, otpauthUrl: null }
      throw failure(res, 'Authenticator setup could not be loaded.')
    },

    async activateTotp(code: string): Promise<void> {
      checkCode({ kind: 'totp', code })
      if (!apiMode) {
        if (code.trim() === MOCK_REJECTED_CODE) throw new UserFacingError('That code did not match. Check the time on your phone and try again.')
        return
      }
      const res = await call(AUTH_PATHS.totp, json('POST', { code: code.trim() }))
      if (res.status === 400) throw new UserFacingError('That code did not match. Check the time on your phone and try again.')
      if (!isOk(res)) throw failure(res, 'The authenticator app could not be turned on.')
    },

    /** The unused codes; the server shows them once, so call it only from an explicit click. */
    async viewRecoveryCodes(): Promise<string[]> {
      if (!apiMode) return recoveryCodesFor(recoveryGeneration)
      const res = await call(AUTH_PATHS.recoveryCodes)
      if (!isOk(res)) throw failure(res, 'Recovery codes could not be loaded.')
      return readCodes(res)
    },

    /** Creates a fresh set of single-use recovery codes; earlier codes stop working. */
    async generateRecoveryCodes(): Promise<string[]> {
      if (!apiMode) {
        recoveryGeneration += 1
        return recoveryCodesFor(recoveryGeneration)
      }
      const res = await call(AUTH_PATHS.recoveryCodes, json('POST', {}))
      if (!isOk(res)) throw failure(res, 'Recovery codes could not be created.')
      return readCodes(res)
    },

    /** Resolves true when saving the passkey also created this account's first recovery codes. */
    async registerPasskey(name: string, signal?: AbortSignal): Promise<boolean> {
      const label = name.trim()
      if (!label) throw new UserFacingError('Name this passkey, for example "Work laptop".')
      if (!apiMode) return false
      const options = await call(`${AUTH_PATHS.passkeys}?passwordless`, { signal })
      if (!isOk(options)) throw failure(options, 'Passkey registration is not available right now.')
      const credential = await createPasskey(options.body, signal)
      const res = await call(AUTH_PATHS.passkeys, { ...json('POST', { name: label, credential, passwordless: true }), signal })
      if (!isOk(res)) throw failure(res, 'The passkey could not be saved.')
      return asRecord(asRecord(res.body).meta).recovery_codes_generated === true
    },

    /**
     * Confirms the password alone, for an account that has no second factor yet and is setting
     * one up. It opens no step-up window: privileged actions still need a second factor.
     */
    async reauthenticateWithPassword(password: string): Promise<void> {
      if (!signedInUser.mustEnrollMfa) throw new StepUpRequiredError()
      if (!password) throw new UserFacingError('Enter your password.')
      if (!apiMode) return
      const res = await call(AUTH_PATHS.reauthenticate, json('POST', { password }))
      if (res.status === 400) throw new UserFacingError('That password did not match. Try again.')
      if (!isOk(res)) throw failure(res, 'Your password could not be checked. Try again.')
    },

    /** Second-factor reauthentication with an authenticator app code, then the step-up window. Never a password-only check. */
    async verifyStepUp(input: TotpCode): Promise<number | null> {
      checkCode({ kind: 'totp', code: input.code })
      if (!apiMode) {
        if (input.code.trim() === MOCK_REJECTED_CODE) throw new UserFacingError('That code did not match. Try again.')
        return confirmStepUp()
      }
      const res = await call(AUTH_PATHS.mfaReauthenticate, json('POST', { code: input.code.trim() }))
      if (res.status === 400) throw new UserFacingError('That code did not match. Try again.')
      if (!isOk(res)) throw failure(res, 'The code could not be checked. Try again.')
      return confirmStepUp()
    },

    async verifyStepUpWithPasskey(signal?: AbortSignal): Promise<number | null> {
      if (!apiMode) return confirmStepUp()
      const options = await call(AUTH_PATHS.passkeyReauthenticate, { signal })
      if (!isOk(options)) throw failure(options, 'Passkey check is not available right now.')
      const credential = await getPasskey(options.body, signal)
      const res = await call(AUTH_PATHS.passkeyReauthenticate, { ...json('POST', { credential }), signal })
      if (res.status === 400 || res.status === 403) throw new UserFacingError('The passkey was not accepted.')
      if (!isOk(res)) throw failure(res, 'The passkey was not accepted.')
      return confirmStepUp()
    },

    stepUpValidUntil: (): number | null => (stepUpUntil !== null && stepUpUntil > now() ? stepUpUntil : null),

    hasRecentStepUp: (): boolean => stepUpUntil !== null && stepUpUntil > now(),

    /** Forget the local window, for example after the server refused with step_up_required. */
    clearStepUp: (): void => {
      stepUpUntil = null
    },

    assertRecentStepUp(): void {
      if (stepUpUntil === null || stepUpUntil <= now()) throw new StepUpRequiredError()
    },

    async listSessions(): Promise<ActiveSession[]> {
      if (!apiMode) return mockSessions.map((s) => ({ ...s }))
      const res = await call(AUTH_PATHS.sessions)
      if (!isOk(res)) throw failure(res, 'Your sessions could not be loaded.')
      return items(res.body)
        .map((row) => {
          const r = asRecord(row)
          return {
            id: str(r.id) ?? '',
            device: deviceName(str(r.user_agent) ?? 'Unknown device'),
            createdAt: str(r.created_at) ?? '',
            lastSeenAt: str(r.last_seen_at) ?? '',
            expiresAt: str(r.absolute_expires_at) ?? '',
            privileged: r.is_privileged === true,
            current: r.is_current === true,
            stepUpVerifiedAt: str(r.step_up_verified_at),
          }
        })
        .filter((s) => s.id)
    },

    async revokeSession(id: string): Promise<void> {
      const target = id.trim()
      if (!target) throw new UserFacingError('Choose a session to sign out.')
      if (!apiMode) {
        if (mockSessions.some((s) => s.id === target && s.current)) throw new UserFacingError('Use Sign out to end this session.')
        mockSessions = mockSessions.filter((s) => s.id !== target)
        return
      }
      const res = await call(`${AUTH_PATHS.sessions}/${encodeURIComponent(target)}`, { method: 'DELETE' })
      if (!isOk(res) && res.status !== 404) throw failure(res, 'That session could not be signed out.')
    },

    async revokeOtherSessions(idempotencyKey: string = newIdempotencyKey()): Promise<number> {
      if (!apiMode) {
        const before = mockSessions.length
        mockSessions = mockSessions.filter((s) => s.current)
        return before - mockSessions.length
      }
      const res = await call(AUTH_PATHS.revokeOtherSessions, json('POST', {}, idempotencyKey))
      if (!isOk(res)) throw failure(res, 'Other sessions could not be signed out.')
      const revoked = asRecord(res.body).revoked
      return typeof revoked === 'number' ? revoked : 0
    },

    async listMfaRecoveryRequests(): Promise<MfaRecoveryRequest[]> {
      if (!apiMode) return mockRecoveries.map((r) => ({ ...r }))
      const res = await call(AUTH_PATHS.mfaRecovery)
      if (!isOk(res)) throw failure(res, 'Recovery requests could not be loaded.')
      return items(res.body).map(toRecoveryRequest)
    },

    /** An administrator opens recovery for someone else's account; a second administrator decides it. */
    async openMfaRecovery(userId: string, reason: string, idempotencyKey: string = newIdempotencyKey()): Promise<MfaRecoveryRequest> {
      const target = userId.trim()
      if (!target) throw new UserFacingError('Enter the account to recover.')
      const problem = recoveryReasonProblem(reason)
      if (problem) throw new UserFacingError(problem)
      if (!apiMode) {
        requireStepUpForMock()
        if (target === signedInUser.memberId) throw new UserFacingError('You cannot open recovery for your own account.')
        const created: MfaRecoveryRequest = {
          id: `REC-${String(mockRecoveries.length + 1).padStart(4, '0')}`,
          userId: target,
          requestedById: signedInUser.memberId,
          approvedById: null,
          status: 'pending',
          reason: reason.trim(),
          createdAt: new Date(now()).toISOString(),
          expiresAt: new Date(now() + 24 * 3_600_000).toISOString(),
          decidedAt: null,
          completedAt: null,
        }
        mockRecoveries = [created, ...mockRecoveries]
        return { ...created }
      }
      if (!isAccountId(target)) throw new UserFacingError('Enter the account id from the access roster, not a team member id.')
      const res = await call(AUTH_PATHS.mfaRecovery, json('POST', { user_id: target, reason: reason.trim() }, idempotencyKey))
      if (!isOk(res)) throw failure(res, 'The recovery request could not be opened.')
      return toRecoveryRequest(res.body)
    },

    async decideMfaRecovery(id: string, decision: 'approve' | 'reject', idempotencyKey: string = newIdempotencyKey()): Promise<MfaRecoveryRequest> {
      const target = id.trim()
      if (!target) throw new UserFacingError('Choose a recovery request.')
      if (!apiMode) {
        requireStepUpForMock()
        const found = mockRecovery(target)
        const decided: MfaRecoveryRequest = {
          ...found,
          status: decision === 'approve' ? 'approved' : 'rejected',
          approvedById: decision === 'approve' ? signedInUser.memberId : null,
          decidedAt: new Date(now()).toISOString(),
        }
        mockRecoveries = mockRecoveries.map((r) => (r.id === target ? decided : r))
        return { ...decided }
      }
      const res = await call(`${AUTH_PATHS.mfaRecovery}/${encodeURIComponent(target)}/${decision}`, json('POST', {}, idempotencyKey))
      if (res.status === 409) throw new UserFacingError('Someone has already decided this recovery request. The list has been refreshed.')
      if (!isOk(res)) throw failure(res, 'The recovery request could not be updated.')
      return toRecoveryRequest(res.body)
    },

    /** One key per request on the form, so a retried send never files the request twice. */
    async requestAccess(input: AccessRequestInput, idempotencyKey: string = newIdempotencyKey()): Promise<AccessRequestReceipt> {
      const reason = input.reason.trim()
      if (reason.length < MIN_ACCESS_REASON) throw new UserFacingError('Say in at least 10 characters why you need this access.')
      if (reason.length > MAX_ACCESS_REASON) throw new UserFacingError('Keep the reason to 1000 characters or fewer.')
      if (HIDDEN_CHARACTERS.test(reason)) throw new UserFacingError('Remove hidden or formatting characters from the reason, then send it again.')
      if (!signedInUser.authenticated) throw new UserFacingError('Sign in before requesting access.')
      const path = requestPath(input.path)
      const refusal = input.refusal.replace(new RegExp(HIDDEN_CHARACTERS.source, 'g'), '').slice(0, MAX_ACCESS_REFUSAL)
      if (!apiMode) {
        const duplicate = mockAccessRequests.some((r) => r.status === 'submitted' && r.requesterId === signedInUser.memberId && r.kind === input.kind && r.path === path)
        if (duplicate) throw new UserFacingError(DUPLICATE_ACCESS_REQUEST)
        const id = `AR-${String(mockAccessRequests.length + 1).padStart(4, '0')}`
        mockAccessRequests = [
          ...mockAccessRequests,
          { id, requesterId: signedInUser.memberId, requesterName: signedInUser.name, requesterEmail: '', kind: input.kind, reason, path, refusal, status: 'submitted', decidedById: null, decisionNote: '', createdAt: new Date(now()).toISOString(), decidedAt: null },
        ]
        return { id, status: 'submitted' }
      }
      const res = await call(AUTH_PATHS.accessRequests, json('POST', { kind: input.kind, reason, path, refusal }, idempotencyKey))
      if (res.status === 409) throw new UserFacingError(DUPLICATE_ACCESS_REQUEST)
      if (!isOk(res)) throw failure(res, 'The request could not be sent. Try again.')
      const id = str(asRecord(res.body).id)
      if (!id) throw new UserFacingError('The server did not confirm the request. Check with an access administrator before sending it again.')
      return { id, status: 'submitted' }
    },

    async listAccessRequests(status: AccessRequestStatus): Promise<AccessRequest[]> {
      assertAllowed(signedInUser, 'access.view', { grantExpiresAt: signedInUser.grantExpiresAt })
      if (!apiMode) return mockAccessRequests.filter((r) => r.status === status).map((r) => ({ ...r }))
      const res = await call(`${AUTH_PATHS.accessRequests}?status=${encodeURIComponent(status)}`)
      if (!isOk(res)) throw failure(res, 'Access requests could not be loaded.')
      return items(res.body).map(toAccessRequest)
    },

    /** The signed-in person's own requests, newest first, whatever their role. */
    async listMyAccessRequests(offset = 0): Promise<{ rows: AccessRequest[]; hasMore: boolean }> {
      if (!signedInUser.authenticated) throw new UserFacingError('Sign in again to continue.')
      const limit = 50
      if (!apiMode) {
        const own = mockAccessRequests.filter((r) => r.requesterId === signedInUser.memberId).slice().reverse()
        return { rows: own.slice(offset, offset + limit).map((r) => ({ ...r })), hasMore: own.length > offset + limit }
      }
      const res = await call(`${AUTH_PATHS.myAccessRequests}?offset=${offset}&limit=${limit}`)
      if (!isOk(res)) throw failure(res, 'Your access requests could not be loaded.')
      const rows = items(res.body).map(toAccessRequest)
      return { rows, hasMore: rows.length === limit }
    },

    /** Records the decision only: resolving a request does not grant anything, the grant is made separately. */
    async decideAccessRequest(id: string, decision: AccessDecision, note: string, idempotencyKey: string = newIdempotencyKey()): Promise<AccessRequest> {
      const target = id.trim()
      if (!target) throw new UserFacingError('Choose an access request.')
      const problem = decisionNoteProblem(note) ?? (HIDDEN_CHARACTERS.test(note) ? 'Remove hidden or formatting characters from the note.' : null)
      if (problem) throw new UserFacingError(problem)
      assertAllowed(signedInUser, 'access.decide', { grantExpiresAt: signedInUser.grantExpiresAt })
      if (!apiMode) {
        requireStepUpForMock()
        const found = mockAccessRequests.find((r) => r.id === target)
        if (!found) throw new UserFacingError('That access request no longer exists.')
        if (found.requesterId === signedInUser.memberId) throw new UserFacingError('You cannot decide your own access request.')
        if (found.status !== 'submitted') throw new UserFacingError(ACCESS_ALREADY_DECIDED)
        const decided: AccessRequest = {
          ...found,
          status: decision === 'resolve' ? 'resolved' : 'declined',
          decidedById: signedInUser.memberId,
          decisionNote: note.trim(),
          decidedAt: new Date(now()).toISOString(),
        }
        mockAccessRequests = mockAccessRequests.map((r) => (r.id === target ? decided : r))
        return { ...decided }
      }
      const res = await call(`${AUTH_PATHS.accessRequests}/${encodeURIComponent(target)}/${decision}`, json('POST', { note: note.trim() }, idempotencyKey))
      if (res.status === 409) throw new UserFacingError(ACCESS_ALREADY_DECIDED)
      if (!isOk(res)) throw failure(res, 'The access request could not be updated.')
      return toAccessRequest(res.body)
    },
  }
}

export type AuthApi = ReturnType<typeof createAuthApi>

/** The app's auth client: API mode when VITE_API_BASE_URL is set, deterministic mock handlers otherwise. */
export const authApi: AuthApi = createAuthApi({ apiMode: isServerApiMode, baseUrl: apiBaseUrl, clearOnSessionChange: true })

let rereading = false
// A page sends several requests at once and all of them are refused together, so the account is read once
registerAccessEndedHandler(() => {
  if (rereading) return
  rereading = true
  void authApi
    .refreshIdentity()
    .catch(() => undefined)
    .finally(() => (rereading = false))
})
