import { apiBaseUrl, apiErrorMessage, apiFetch, hasCsrfToken, isApiMode, type RawApiResponse } from './apiClient'
import { StepUpRequiredError, UserFacingError } from './errors'
import type { DutyScope } from './missionTypes'
import { devSessionIdentity, signedInUser, signInSession, signOutSession, subscribeSession, type SessionIdentity } from './session'

/** API paths, relative to the API root (VITE_API_BASE_URL, e.g. https://host/api/v1). */
export const AUTH_PATHS = {
  login: '/auth/auth/login',
  mfaAuthenticate: '/auth/auth/2fa/authenticate',
  passkeyLogin: '/auth/auth/webauthn/login',
  session: '/auth/auth/session',
  me: '/me',
  acceptInvitation: '/invitations/accept',
  totp: '/auth/account/authenticators/totp',
  recoveryCodes: '/auth/account/authenticators/recovery-codes',
  passkeys: '/auth/account/authenticators/webauthn',
  stepUp: '/auth/step-up',
  sessions: '/sessions',
  revokeOtherSessions: '/sessions/revoke-others',
  mfaRecovery: '/mfa-recovery',
  accessRequests: '/access-requests',
} as const

export const STEP_UP_WINDOW_MINUTES = 5
export const MIN_PASSWORD_LENGTH = 12

export type MfaCodeKind = 'totp' | 'recovery'
export interface MfaCode {
  kind: MfaCodeKind
  code: string
}

export type LoginResult = { status: 'authenticated'; identity: SessionIdentity } | { status: 'mfa_required' }

export interface TotpSetup {
  active: boolean
  secret: string | null
  otpauthUrl: string | null
}

export interface ActiveSession {
  id: string
  device: string
  location: string
  lastActive: string
  current: boolean
}

export type RecoveryState = 'awaiting_approval' | 'cooling_off' | 'completed'

export interface MfaRecoveryStatus {
  state: RecoveryState
  approvalsRequired: number
  approvalsReceived: number
  coolingOffHours: number
  coolingOffEndsAt: string | null
}

export type AccessRequestKind = 'access' | 'renewal'

export interface AccessRequestInput {
  kind: AccessRequestKind
  reason: string
  path: string
  refusal: string
}

export interface AccessRequestReceipt {
  id: string
  status: 'submitted'
}

export type InvitationProblem = 'invalid' | 'expired' | 'consumed'

export class InvitationError extends UserFacingError {
  readonly problem: InvitationProblem

  constructor(problem: InvitationProblem) {
    super(invitationMessages[problem])
    this.problem = problem
  }
}

const invitationMessages: Record<InvitationProblem, string> = {
  invalid: 'This invitation link is not valid. Ask an administrator for a new invitation.',
  expired: 'This invitation has expired. Ask an administrator to send a new one.',
  consumed: 'This invitation was already used. Sign in instead, or ask for a new invitation.',
}

export function isWellFormedInvitationToken(token: string): boolean {
  const value = token.trim()
  return value.length > 0 && value.length <= 512 && !/[\s/]/.test(value) && !Array.from(value).some((ch) => ch.charCodeAt(0) < 0x20 || ch.charCodeAt(0) === 0x7f)
}

/** Waiting for /me at start-up: short, because nothing renders until it answers. */
export const RESTORE_TIMEOUT_MS = 10_000

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const TOTP_RE = /^\d{6}$/
const RECOVERY_RE = /^[A-Za-z0-9]{4,12}(?:-[A-Za-z0-9]{4,12}){0,3}$/

export function mfaCodeProblem({ kind, code }: MfaCode): string | null {
  const value = code.trim()
  if (kind === 'totp') return TOTP_RE.test(value) ? null : 'Enter the 6-digit code from your authenticator app.'
  return RECOVERY_RE.test(value) ? null : 'Enter one of your recovery codes, for example ABCD-EFGH.'
}

export const emailProblem = (email: string) => (EMAIL_RE.test(email.trim()) ? null : 'Enter a valid email address.')

export const recoveryReasonProblem = (reason: string) =>
  reason.trim().length >= 10 ? null : 'Say what happened and give a phone number officers can call.'

export const passwordProblem = (password: string) =>
  password.trim().length >= MIN_PASSWORD_LENGTH ? null : `Use at least ${MIN_PASSWORD_LENGTH} characters, not counting spaces at the ends.`

const asRecord = (value: unknown): Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {}

const str = (value: unknown): string | null => (typeof value === 'string' && value.trim() ? value.trim() : null)

const initialsOf = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? '')
    .join('')

/** Reads the signed-in identity from GET /me (camelCase or snake_case). */
export function parseIdentity(raw: unknown): SessionIdentity {
  const body = asRecord(raw)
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
  }
}

/** The server answers 401 with a pending `mfa_authenticate` flow when a second factor is needed. */
function needsMfa(res: RawApiResponse): boolean {
  if (res.status !== 401) return false
  const flows = asRecord(asRecord(res.body).data).flows
  return Array.isArray(flows) && flows.some((f) => asRecord(f).id === 'mfa_authenticate' && asRecord(f).is_pending === true)
}

function failure(res: RawApiResponse, fallback: string): UserFacingError {
  if (res.status === 429) return new UserFacingError('Too many attempts. Wait a minute, then try again.', { retryable: true })
  if (res.status >= 500) return new UserFacingError('The server could not complete this. Try again shortly.', { retryable: true })
  if (res.status === 403) return new UserFacingError(apiErrorMessage(res.body) ?? 'You do not have permission to do this.')
  return new UserFacingError(apiErrorMessage(res.body) ?? fallback)
}

const isOk = (res: RawApiResponse) => res.status >= 200 && res.status < 300

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
})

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

type JsonCredentials = {
  parseRequestOptionsFromJSON?: (options: unknown) => PublicKeyCredentialRequestOptions
  parseCreationOptionsFromJSON?: (options: unknown) => PublicKeyCredentialCreationOptions
}

function passkeySupport(): JsonCredentials {
  const pkc = (globalThis as { PublicKeyCredential?: JsonCredentials }).PublicKeyCredential
  if (!pkc || typeof navigator === 'undefined' || !navigator.credentials) {
    throw new UserFacingError('This browser does not support passkeys. Use your password and authenticator app.')
  }
  return pkc
}

const credentialJson = (credential: Credential | null): unknown => {
  if (!credential) throw new UserFacingError('The passkey request was cancelled.')
  return (credential as unknown as { toJSON(): unknown }).toJSON()
}

export interface AuthApiOptions {
  apiMode: boolean
  baseUrl: string
  now?: () => number
  /** Clears the step-up window whenever the signed-in identity changes. */
  clearOnSessionChange?: boolean
}

export function createAuthApi({ apiMode, baseUrl, now = Date.now, clearOnSessionChange = false }: AuthApiOptions) {
  const send = (path: string, init?: RequestInit, timeoutMs?: number) => apiFetch(baseUrl, path, init, timeoutMs)
  /** Before the first sign-in there may be no CSRF cookie yet, so fetch one before an unsafe call. */
  const call = async (path: string, init?: RequestInit) => {
    const method = (init?.method ?? 'GET').toUpperCase()
    if (method !== 'GET' && method !== 'HEAD' && !hasCsrfToken()) await send(AUTH_PATHS.session).catch(() => undefined)
    return send(path, init)
  }
  let stepUpUntil: number | null = null
  const usedInvitations = new Set<string>()
  let recoveryGeneration = 0
  let accessRequestCount = 0
  let mockSessions: ActiveSession[] = [
    { id: 'SES-CURRENT', device: 'This browser', location: 'Nairobi, KE', lastActive: 'Active now', current: true },
    { id: 'SES-PHONE', device: 'Phone browser', location: 'Nairobi, KE', lastActive: '2 hours ago', current: false },
    { id: 'SES-LAPTOP', device: 'Office laptop', location: 'Meru, KE', lastActive: 'Yesterday', current: false },
  ]

  if (clearOnSessionChange) subscribeSession(() => (stepUpUntil = null))

  const checkCode = (input: MfaCode) => {
    const problem = mfaCodeProblem(input)
    if (problem) throw new UserFacingError(problem)
  }

  const fetchMe = async (): Promise<SessionIdentity | null> => {
    if (!apiMode) {
      if (!signedInUser.authenticated) return null
      return { ...signedInUser, scope: [...signedInUser.scope] }
    }
    const res = await call(AUTH_PATHS.me)
    if (res.status === 401) return null
    if (!isOk(res)) throw failure(res, 'Your account could not be loaded.')
    return parseIdentity(res.body)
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

  return {
    async login(email: string, password: string): Promise<LoginResult> {
      const problem = emailProblem(email) ?? (password ? null : 'Enter your password.')
      if (problem) throw new UserFacingError(problem)
      if (!apiMode) return { status: 'mfa_required' }
      const res = await call(AUTH_PATHS.login, json('POST', { email: email.trim(), password }))
      if (needsMfa(res)) return { status: 'mfa_required' }
      if (res.status === 400 || res.status === 401) throw new UserFacingError('The email or password is not right.')
      if (!isOk(res)) throw failure(res, 'Sign-in failed. Try again.')
      return { status: 'authenticated', identity: await identityAfterAuth() }
    },

    async verifyMfa(input: MfaCode): Promise<SessionIdentity> {
      checkCode(input)
      if (!apiMode) {
        if (input.code.trim() === MOCK_REJECTED_CODE) throw new UserFacingError('That code did not match. Check your authenticator app and try again.')
        return devSessionIdentity()
      }
      const res = await call(AUTH_PATHS.mfaAuthenticate, json('POST', { code: input.code.trim() }))
      if (res.status === 400) throw new UserFacingError('That code did not match. Check your authenticator app and try again.')
      if (!isOk(res)) throw failure(res, 'The code could not be checked. Try again.')
      return identityAfterAuth()
    },

    async loginWithPasskey(): Promise<SessionIdentity> {
      if (!apiMode) return devSessionIdentity()
      const pkc = passkeySupport()
      if (!pkc.parseRequestOptionsFromJSON) throw new UserFacingError('This browser cannot start a passkey sign-in.')
      const options = await call(AUTH_PATHS.passkeyLogin)
      if (!isOk(options)) throw failure(options, 'Passkey sign-in is not available right now.')
      const requestOptions = asRecord(asRecord(options.body).data).request_options ?? asRecord(options.body).request_options
      const credential = await navigator.credentials.get({ publicKey: pkc.parseRequestOptionsFromJSON(asRecord(requestOptions).publicKey ?? requestOptions) })
      const res = await call(AUTH_PATHS.passkeyLogin, json('POST', { credential: credentialJson(credential) }))
      if (!isOk(res)) throw failure(res, 'The passkey was not accepted.')
      return identityAfterAuth()
    },

    fetchMe,

    async signOut(): Promise<void> {
      // Local first: a slow or offline server must not keep this tab signed in while the call waits
      stepUpUntil = null
      signOutSession()
      if (apiMode) await call(AUTH_PATHS.session, { method: 'DELETE' })
    },

    async restoreSession(): Promise<boolean> {
      if (!apiMode) return signedInUser.authenticated
      try {
        const res = await send(AUTH_PATHS.me, {}, RESTORE_TIMEOUT_MS)
        if (!isOk(res)) return false
        signInSession(parseIdentity(res.body))
        return true
      } catch {
        return false
      }
    },

    async acceptInvitation(token: string, password: string): Promise<SessionIdentity> {
      const cleanToken = token.trim()
      if (!isWellFormedInvitationToken(cleanToken)) throw new InvitationError('invalid')
      const problem = passwordProblem(password)
      if (problem) throw new UserFacingError(problem)
      if (!apiMode) {
        if (usedInvitations.has(cleanToken)) throw new InvitationError('consumed')
        usedInvitations.add(cleanToken)
        return devSessionIdentity()
      }
      const res = await call(AUTH_PATHS.acceptInvitation, json('POST', { token: cleanToken, password }))
      if (isOk(res)) return parseIdentity(res.body)
      const code = str(asRecord(res.body).code)
      if (res.status === 410 || code === 'invitation_expired') throw new InvitationError(code === 'invitation_consumed' ? 'consumed' : 'expired')
      if (code === 'invitation_consumed') throw new InvitationError('consumed')
      if (res.status === 400 || res.status === 404) {
        const message = apiErrorMessage(res.body)
        if (res.status === 400 && message && code !== 'invitation_invalid') throw new UserFacingError(message)
        throw new InvitationError('invalid')
      }
      throw failure(res, 'The invitation could not be accepted. Try again.')
    },

    async getTotpSetup(): Promise<TotpSetup> {
      if (!apiMode) {
        const secret = derived(`totp:${signedInUser.memberId}`, 32, BASE32)
        const label = encodeURIComponent(`BeneMS:${signedInUser.name || signedInUser.memberId}`)
        return { active: false, secret, otpauthUrl: `otpauth://totp/${label}?secret=${secret}&issuer=BeneMS` }
      }
      const res = await call(AUTH_PATHS.totp)
      const meta = asRecord(asRecord(res.body).meta)
      if (res.status === 404 || isOk(res)) {
        const secret = str(meta.secret) ?? str(asRecord(res.body).secret)
        const url = str(meta.totp_url) ?? str(asRecord(res.body).otpauthUrl)
        return { active: res.status !== 404 && !secret, secret, otpauthUrl: url }
      }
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

    /** Creates a fresh set of single-use recovery codes; earlier codes stop working. */
    async generateRecoveryCodes(): Promise<string[]> {
      if (!apiMode) {
        recoveryGeneration += 1
        return recoveryCodesFor(recoveryGeneration)
      }
      const res = await call(AUTH_PATHS.recoveryCodes, json('POST'))
      if (!isOk(res)) throw failure(res, 'Recovery codes could not be created.')
      const data = asRecord(asRecord(res.body).data)
      const codes = data.unused_codes ?? asRecord(res.body).codes
      if (!Array.isArray(codes) || !codes.every((c) => typeof c === 'string')) {
        throw new UserFacingError('The server returned recovery codes this app cannot read.')
      }
      return codes as string[]
    },

    async registerPasskey(name: string): Promise<void> {
      const label = name.trim()
      if (!label) throw new UserFacingError('Name this passkey, for example "Work laptop".')
      if (!apiMode) return
      const pkc = passkeySupport()
      if (!pkc.parseCreationOptionsFromJSON) throw new UserFacingError('This browser cannot register a passkey.')
      const options = await call(`${AUTH_PATHS.passkeys}?passwordless`)
      if (!isOk(options)) throw failure(options, 'Passkey registration is not available right now.')
      const creation = asRecord(asRecord(options.body).data).creation_options ?? asRecord(options.body).creation_options
      const credential = await navigator.credentials.create({ publicKey: pkc.parseCreationOptionsFromJSON(asRecord(creation).publicKey ?? creation) })
      const res = await call(AUTH_PATHS.passkeys, json('POST', { name: label, credential: credentialJson(credential) }))
      if (!isOk(res)) throw failure(res, 'The passkey could not be saved.')
    },

    async verifyStepUp(input: MfaCode): Promise<number> {
      checkCode(input)
      const fallbackUntil = now() + STEP_UP_WINDOW_MINUTES * 60_000
      if (!apiMode) {
        if (input.code.trim() === MOCK_REJECTED_CODE) throw new UserFacingError('That code did not match. Try again.')
        stepUpUntil = fallbackUntil
        return stepUpUntil
      }
      const res = await call(AUTH_PATHS.stepUp, json('POST', { code: input.code.trim(), kind: input.kind }))
      if (res.status === 400 || res.status === 401) throw new UserFacingError('That code did not match. Try again.')
      if (!isOk(res)) throw failure(res, 'The code could not be checked. Try again.')
      const body = asRecord(res.body)
      const until = Date.parse(str(body.validUntil) ?? str(body.valid_until) ?? '')
      // The server clock may differ from this one; a time already past here means skew, not an instant expiry
      stepUpUntil = Number.isNaN(until) || until <= now() ? fallbackUntil : Math.min(until, fallbackUntil)
      return stepUpUntil
    },

    stepUpValidUntil: (): number | null => (stepUpUntil !== null && stepUpUntil > now() ? stepUpUntil : null),

    hasRecentStepUp: (): boolean => stepUpUntil !== null && stepUpUntil > now(),

    assertRecentStepUp(): void {
      if (stepUpUntil === null || stepUpUntil <= now()) throw new StepUpRequiredError()
    },

    async listSessions(): Promise<ActiveSession[]> {
      if (!apiMode) return mockSessions.map((s) => ({ ...s }))
      const res = await call(AUTH_PATHS.sessions)
      if (!isOk(res)) throw failure(res, 'Your sessions could not be loaded.')
      const rows = Array.isArray(res.body) ? res.body : asRecord(res.body).results
      if (!Array.isArray(rows)) throw new UserFacingError('The server returned sessions this app cannot read.')
      return rows.map((row) => {
        const r = asRecord(row)
        return {
          id: str(r.id) ?? '',
          device: str(r.device) ?? str(r.user_agent) ?? 'Unknown device',
          location: str(r.location) ?? str(r.ip) ?? 'Unknown location',
          lastActive: str(r.lastActive) ?? str(r.last_seen_at) ?? '',
          current: r.current === true || r.is_current === true,
        }
      }).filter((s) => s.id)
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

    async revokeOtherSessions(): Promise<void> {
      if (!apiMode) {
        mockSessions = mockSessions.filter((s) => s.current)
        return
      }
      const res = await call(AUTH_PATHS.revokeOtherSessions, json('POST'))
      if (!isOk(res)) throw failure(res, 'Other sessions could not be signed out.')
    },

    /** Same answer whether or not the email has an account, so it cannot be used to find accounts. */
    async requestMfaRecovery(email: string, reason: string): Promise<MfaRecoveryStatus> {
      const problem = emailProblem(email) ?? recoveryReasonProblem(reason)
      if (problem) throw new UserFacingError(problem)
      if (!apiMode) {
        return { state: 'awaiting_approval', approvalsRequired: 2, approvalsReceived: 0, coolingOffHours: 24, coolingOffEndsAt: null }
      }
      const res = await call(AUTH_PATHS.mfaRecovery, json('POST', { email: email.trim(), reason: reason.trim() }))
      if (!isOk(res)) throw failure(res, 'The recovery request could not be sent. Try again.')
      const b = asRecord(res.body)
      const state = b.state === 'cooling_off' || b.state === 'completed' ? b.state : 'awaiting_approval'
      const num = (v: unknown, d: number) => (typeof v === 'number' && Number.isFinite(v) ? v : d)
      return {
        state,
        approvalsRequired: num(b.approvalsRequired ?? b.approvals_required, 2),
        approvalsReceived: num(b.approvalsReceived ?? b.approvals_received, 0),
        coolingOffHours: num(b.coolingOffHours ?? b.cooling_off_hours, 24),
        coolingOffEndsAt: str(b.coolingOffEndsAt) ?? str(b.cooling_off_ends_at),
      }
    },

    async requestAccess(input: AccessRequestInput): Promise<AccessRequestReceipt> {
      const reason = input.reason.trim()
      if (reason.length < 10) throw new UserFacingError('Say in at least 10 characters why you need this access.')
      if (!signedInUser.authenticated) throw new UserFacingError('Sign in before requesting access.')
      if (!apiMode) {
        accessRequestCount += 1
        return { id: `AR-${String(accessRequestCount).padStart(4, '0')}`, status: 'submitted' }
      }
      const res = await call(AUTH_PATHS.accessRequests, json('POST', { ...input, reason }))
      if (!isOk(res)) throw failure(res, 'The request could not be sent. Try again.')
      const id = str(asRecord(res.body).id)
      if (!id) throw new UserFacingError('The server did not confirm the request.')
      return { id, status: 'submitted' }
    },
  }
}

export type AuthApi = ReturnType<typeof createAuthApi>

/** The app's auth client: API mode when VITE_API_BASE_URL is set, deterministic mock handlers otherwise. */
export const authApi: AuthApi = createAuthApi({ apiMode: isApiMode, baseUrl: apiBaseUrl, clearOnSessionChange: true })
