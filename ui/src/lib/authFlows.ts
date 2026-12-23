import type { AuthApi, MfaCode } from './authApi'
import { saveOwnFile } from './download'
import { UserFacingError } from './errors'
import { signInSession } from './session'

/**
 * Where to go after sign-in: only a path inside this app. Anything that could leave the origin
 * (`//host`, `/\host`, `https:`, control characters) falls back to the home page.
 */
export function safeInternalPath(candidate: unknown, fallback = '/'): string {
  if (typeof candidate !== 'string') return fallback
  const path = candidate.trim()
  if (!path.startsWith('/') || path.startsWith('//') || path.includes('\\')) return fallback
  if (Array.from(path).some((ch) => ch.charCodeAt(0) < 0x20 || ch.charCodeAt(0) === 0x7f)) return fallback
  if (/^\/(login|invite\/|mfa\/recovery)/i.test(path)) return fallback
  return path
}

export interface FromState {
  from?: string
}

export type PasswordStep = 'mfa' | 'signed-in'

export async function signInWithPassword(api: Pick<AuthApi, 'login'>, email: string, password: string): Promise<PasswordStep> {
  const result = await api.login(email, password)
  if (result.status === 'mfa_required') return 'mfa'
  signInSession(result.identity)
  return 'signed-in'
}

export async function completeMfaSignIn(api: Pick<AuthApi, 'verifyMfa'>, code: MfaCode): Promise<void> {
  signInSession(await api.verifyMfa(code))
}

export async function signInWithPasskey(api: Pick<AuthApi, 'loginWithPasskey'>): Promise<void> {
  signInSession(await api.loginWithPasskey())
}

export async function acceptInvite(
  api: Pick<AuthApi, 'acceptInvitation'>,
  token: string,
  password: string,
  confirm: string,
): Promise<void> {
  if (password !== confirm) throw new UserFacingError('The two passwords do not match.')
  signInSession(await api.acceptInvitation(token, password))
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

export async function copyRecoveryCodes(codes: readonly string[], clipboard: Pick<Clipboard, 'writeText'> | undefined = globalThis.navigator?.clipboard): Promise<void> {
  if (!clipboard) throw new UserFacingError('Copying is not available in this browser. Download the file instead.')
  try {
    await clipboard.writeText(recoveryCodesText(codes))
  } catch {
    throw new UserFacingError('The codes could not be copied. Download the file instead.')
  }
}

export function recoveryCodesBlob(codes: readonly string[], issuedAt?: Date): Blob {
  return new Blob([recoveryCodesText(codes, issuedAt)], { type: 'text/plain;charset=utf-8' })
}

export function downloadRecoveryCodes(codes: readonly string[], save: (fileName: string, blob: Blob) => void = saveOwnFile): void {
  save(RECOVERY_CODES_FILE, recoveryCodesBlob(codes))
}
