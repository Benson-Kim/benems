import { accessBudgetError, apiErrorCode, apiErrorMessage, notifyMfaEnrollmentRequired, type RawApiResponse } from './apiClient'
import { MfaEnrollmentRequiredError, PasswordReauthRequiredError, StepUpRequiredError, UserFacingError } from './errors'
import { signedInUser, signOutSession } from './session'

/** Response reading shared by the auth and access-administration clients. */

/** How the server answered an auth call; a 401 alone does not say which. */
export type AuthOutcome = 'authenticated' | 'mfa_required' | 'reauthentication_required' | 'unauthenticated' | 'conflict'

// Control characters other than tab and newline, and zero-width or direction-changing characters, which the server refuses
// eslint-disable-next-line no-control-regex -- matching control characters is the purpose of this pattern
export const HIDDEN_CHARACTERS = /[\u0000-\u0008\u000B-\u001F\u007F-\u009F\u00AD\u061C\u200B-\u200F\u202A-\u202E\u2060-\u2064\u2066-\u2069\uFEFF]/

export const asRecord = (value: unknown): Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {}

export const str = (value: unknown): string | null => (typeof value === 'string' && value.trim() ? value.trim() : null)

export const text = (value: unknown) => (typeof value === 'string' ? value : '')

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** Server account ids are UUIDs; team member ids (TM-04) name a different record. */
export const isAccountId = (value: string): boolean => UUID_RE.test(value.trim())

const flowsOf = (res: RawApiResponse): Record<string, unknown>[] => {
  const flows = asRecord(asRecord(res.body).data).flows
  return Array.isArray(flows) ? flows.map(asRecord) : []
}

const pendingFlow = (res: RawApiResponse, id: string): boolean => flowsOf(res).some((f) => f.id === id && f.is_pending === true)

const REAUTH_FLOWS = new Set(['reauthenticate', 'mfa_reauthenticate'])

/** The second-factor types the server offers for a pending sign-in, for example `totp` or `webauthn`. */
export function pendingMfaTypes(res: RawApiResponse): string[] {
  const flow = flowsOf(res).find((f) => f.id === 'mfa_authenticate' && f.is_pending === true)
  return Array.isArray(flow?.types) ? flow.types.filter((t): t is string => typeof t === 'string') : []
}

/** Tells apart the meanings the server packs into a 401 (and a 409 for an existing session). */
export function classifyAuthResponse(res: RawApiResponse): AuthOutcome {
  if (res.status >= 200 && res.status < 300) return 'authenticated'
  if (res.status === 409) return 'conflict'
  if (res.status === 401) {
    if (pendingFlow(res, 'mfa_authenticate')) return 'mfa_required'
    // A signed-in session asked to reauthenticate lists the flows without marking one pending
    const signedIn = asRecord(asRecord(res.body).meta).is_authenticated === true
    if (flowsOf(res).some((f) => REAUTH_FLOWS.has(String(f.id)) && (signedIn || f.is_pending === true))) return 'reauthentication_required'
  }
  return 'unauthenticated'
}

export function failure(res: RawApiResponse, fallback: string): UserFacingError {
  // The server wants a fresh check that it is still this person, not a new sign-in
  if (classifyAuthResponse(res) === 'reauthentication_required') {
    const offered = new Set(flowsOf(res).map((f) => f.id))
    return offered.has('mfa_reauthenticate') || !offered.has('reauthenticate') ? new StepUpRequiredError() : new PasswordReauthRequiredError()
  }
  const budget = accessBudgetError(res.body)
  if (budget) return budget
  if (apiErrorCode(res.body) === 'mfa_enrollment_required') {
    notifyMfaEnrollmentRequired()
    return new MfaEnrollmentRequiredError()
  }
  if (res.status === 401) {
    // The server no longer knows this session (revoked on another device, or expired): end it here too
    if (signedInUser.authenticated) signOutSession()
    return new UserFacingError('Your session has ended. Sign in again to continue.')
  }
  if (res.status === 429) return new UserFacingError('Too many attempts. Wait a minute, then try again.')
  if (res.status === 403 && apiErrorCode(res.body) === 'step_up_required') return new StepUpRequiredError()
  if (res.status >= 500) return new UserFacingError('The server could not complete this. Try again shortly.', { retryable: true })
  if (res.status === 403) return new UserFacingError(apiErrorMessage(res.body) ?? 'You do not have permission to do this.')
  return new UserFacingError(apiErrorMessage(res.body) ?? fallback)
}

export const isOk = (res: RawApiResponse) => res.status >= 200 && res.status < 300

export const json = (method: string, body?: unknown, idempotencyKey?: string): RequestInit => ({
  method,
  ...(idempotencyKey ? { headers: { 'Idempotency-Key': idempotencyKey } } : {}),
  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
})

export const items = (body: unknown): unknown[] => {
  const list = Array.isArray(body) ? body : asRecord(body).items
  if (!Array.isArray(list)) throw new UserFacingError('The server returned a list this app cannot read.')
  return list
}
