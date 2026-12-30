import type { AuthApi, MfaCode } from './authApi'
import { forgetChosenAccess } from './chosenAccess'
import { UserFacingError } from './errors'
import { toSafePostLoginPath, type HandedNotice } from './routeState'
import { signInSession, type SessionIdentity } from './session'

/**
 * Where to go after sign-in: only a path inside this app. Anything that could leave the origin
 * (`//host`, `/\host`, `https:`, control characters) falls back to the home page.
 */
export const safeInternalPath = (candidate: unknown): string => toSafePostLoginPath(candidate)

export interface FromState {
  /** The page to return to: a path, or the router location RequireRole saved. */
  from?: unknown
}

/** `enroll`: signed in, but the server wants two-step verification set up before anything else. */
export type PasswordStep = 'mfa' | 'signed-in' | 'enroll'

const startSession = (identity: SessionIdentity): PasswordStep => {
  // Without this, the next reload would leave the access shown now for one chosen in an earlier session
  forgetChosenAccess()
  signInSession(identity)
  return identity.mustEnrollMfa ? 'enroll' : 'signed-in'
}

/** `onSecondStep` receives the second factors the server offers when it asks for one. */
export async function signInWithPassword(
  api: Pick<AuthApi, 'login'>,
  email: string,
  password: string,
  onSecondStep?: (types: readonly string[]) => void,
): Promise<PasswordStep> {
  const result = await api.login(email, password)
  if (result.kind === 'mfa_required') {
    onSecondStep?.(result.types)
    return 'mfa'
  }
  return startSession(result.identity)
}

export async function completeMfaSignInWithPasskey(api: Pick<AuthApi, 'verifyMfaWithPasskey'>, signal?: AbortSignal): Promise<PasswordStep> {
  return startSession(await api.verifyMfaWithPasskey(signal))
}

export async function completeMfaSignIn(api: Pick<AuthApi, 'verifyMfa'>, code: MfaCode): Promise<PasswordStep> {
  return startSession(await api.verifyMfa(code))
}

export async function signInWithPasskey(api: Pick<AuthApi, 'loginWithPasskey'>, signal?: AbortSignal): Promise<PasswordStep> {
  return startSession(await api.loginWithPasskey(signal))
}

export const PASSWORD_SET_NOTICE = 'Your password is set. Sign in with it now to finish setting up your account.'

export interface NextPage {
  to: string
  state?: { notice: HandedNotice }
}

/** Where to go next: set up two-step verification when signed in, else sign in with the new password. */
export async function acceptInvite(
  api: Pick<AuthApi, 'acceptInvitation'>,
  token: string,
  password: string,
  confirm: string,
  displayName = '',
): Promise<NextPage> {
  if (password !== confirm) throw new UserFacingError('The two passwords do not match.')
  const accepted = await api.acceptInvitation(token, password, displayName)
  if (!accepted.identity) return { to: '/login', state: { notice: { tone: 'status', text: PASSWORD_SET_NOTICE } } }
  startSession(accepted.identity)
  return { to: '/mfa/setup' }
}

/**
 * The invitation token arrives as `#token=...` (never sent to any server or written to logs),
 * as `?token=...`, or in the older `/invite/:token` path.
 */
export function extractInviteToken(location: LinkLocation): string {
  return extractLinkSecret(location, 'token', '/invite')
}

/** The password reset key: `#key=...` in new links, or the older `/account/password/reset/:key` path. */
export function extractResetKey(location: LinkLocation): string {
  return extractLinkSecret(location, 'key', PASSWORD_RESET_PATH)
}

export const PASSWORD_RESET_PATH = '/account/password/reset'
export const PASSWORD_FORGOTTEN_PATH = '/account/password/forgotten'

type LinkLocation = { pathname: string; search: string; hash: string }

function extractLinkSecret(location: LinkLocation, param: string, basePath: string): string {
  const fromParams = (raw: string) => new URLSearchParams(raw.replace(/^[#?]/, '')).get(param)?.trim() ?? ''
  const fromHash = fromParams(location.hash)
  if (fromHash) return fromHash
  const fromQuery = fromParams(location.search)
  if (fromQuery) return fromQuery
  const prefix = `${basePath}/`
  const rest = location.pathname.startsWith(prefix) ? location.pathname.slice(prefix.length).replace(/\/$/, '') : ''
  if (!rest || rest.includes('/')) return ''
  try {
    return decodeURIComponent(rest).trim()
  } catch {
    return ''
  }
}

export const recoveryCodesText = (codes: readonly string[], issuedAt: Date = new Date()) =>
  [
    'BeneMS recovery codes',
    `Created ${issuedAt.toISOString().slice(0, 10)}. Each code works once. Keep them offline.`,
    '',
    ...codes,
    '',
  ].join('\n')

export const RECOVERY_CODES_FILE = 'benems-recovery-codes.txt'

type AddressWindow = { location: Pick<Location, 'pathname' | 'search' | 'hash'>; history: Pick<History, 'state' | 'replaceState'> }

/**
 * Removes the invitation token from the address bar and the current history entry, keeping the
 * router's own history state. Returns whether anything was removed.
 */
export function scrubInviteAddress(win: AddressWindow, invitePath: string): boolean {
  const { pathname, search, hash } = win.location
  if (!search && !hash && pathname === invitePath) return false
  win.history.replaceState(win.history.state, '', invitePath)
  return true
}

type CopyDocument = Pick<Document, 'createElement' | 'body'> & { execCommand?: (command: string) => boolean }

/** Clipboard API first, then a hidden read-only textarea; reports failure rather than claiming success. */
export async function copyRecoveryCodes(
  codes: readonly string[],
  clipboard: Pick<Clipboard, 'writeText'> | undefined = globalThis.navigator?.clipboard,
  doc: CopyDocument | undefined = typeof document === 'undefined' ? undefined : document,
): Promise<void> {
  const text = recoveryCodesText(codes)
  if (clipboard) {
    try {
      await clipboard.writeText(text)
      return
    } catch {
      // Permission denied or not focused: try the older copy path below
    }
  }
  if (doc && typeof doc.execCommand === 'function') {
    const area = doc.createElement('textarea')
    area.value = text
    area.readOnly = true
    area.setAttribute('aria-hidden', 'true')
    area.style.position = 'fixed'
    area.style.opacity = '0'
    doc.body.appendChild(area)
    try {
      area.select()
      if (doc.execCommand('copy')) return
    } finally {
      area.remove()
    }
  }
  throw new UserFacingError('The codes could not be copied. Download the file instead.')
}

export function recoveryCodesBlob(codes: readonly string[], issuedAt?: Date): Blob {
  return new Blob([recoveryCodesText(codes, issuedAt)], { type: 'text/plain;charset=utf-8' })
}

export interface RecoveryCodesDownload {
  /** Revokes the file's object URL; safe to call more than once. */
  revoke: () => void
}

const RECOVERY_URL_LIFETIME_MS = 60_000

/**
 * Saves the codes as a plain-text file. Kept apart from the export helpers on purpose: every
 * signed-in person, a Graduate included, must be able to save their own codes, while exports
 * require an export permission. The caller revokes on unmount; a timer revokes regardless.
 */
export function downloadRecoveryCodes(codes: readonly string[], doc: Pick<Document, 'createElement' | 'body'> = document): RecoveryCodesDownload {
  const url = URL.createObjectURL(recoveryCodesBlob(codes))
  let live = true
  const revoke = () => {
    if (!live) return
    live = false
    clearTimeout(timer)
    URL.revokeObjectURL(url)
  }
  const timer = setTimeout(revoke, RECOVERY_URL_LIFETIME_MS)
  const link = doc.createElement('a')
  try {
    link.href = url
    link.download = RECOVERY_CODES_FILE
    link.rel = 'noopener'
    link.style.display = 'none'
    doc.body.appendChild(link)
    link.click()
  } finally {
    link.remove()
  }
  return { revoke }
}

const SIGN_OUT_INCOMPLETE_KEY = 'benems.signOutIncomplete'

/** Remembers, across the full page load that follows a sign-out, that the server never confirmed it. */
export function markServerSignOutIncomplete(storage: Pick<Storage, 'setItem'> | undefined = globalThis.sessionStorage): void {
  try {
    storage?.setItem(SIGN_OUT_INCOMPLETE_KEY, '1')
  } catch {
    // Storage can be unavailable (private mode, quota); the next sign-in still ends the old session
  }
}

/** Reads and clears the marker, so the notice shows once. */
export function takeServerSignOutIncomplete(storage: Pick<Storage, 'getItem' | 'removeItem'> | undefined = globalThis.sessionStorage): boolean {
  try {
    const marked = storage?.getItem(SIGN_OUT_INCOMPLETE_KEY) === '1'
    if (marked) storage?.removeItem(SIGN_OUT_INCOMPLETE_KEY)
    return marked
  } catch {
    return false
  }
}

export const SIGN_OUT_INCOMPLETE_NOTICE =
  'You are signed out on this page, but the server could not be reached to end the session. Sign in again and sign out, or end it from Active sessions on another device.'
