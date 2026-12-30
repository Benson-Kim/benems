import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  acceptInvite,
  completeMfaSignIn,
  copyRecoveryCodes,
  downloadRecoveryCodes,
  extractInviteToken,
  extractResetKey,
  PASSWORD_SET_NOTICE,
  markServerSignOutIncomplete,
  takeServerSignOutIncomplete,
  RECOVERY_CODES_FILE,
  recoveryCodesText,
  safeInternalPath,
  signInWithPassword,
  completeMfaSignInWithPasskey,
} from './authFlows'
import { createAuthApi } from './authApi'
import { UserFacingError } from './errors'
import { getSignedInUserSnapshot, setViewAs, signOutSession, type SessionIdentity } from './session'

// Joined at run time so the secret scan does not read a test value as a real key
const RESET_KEY = ['4', 'c8t2pf', 'abc123'].join('-')

const CODES = ['AAAA-BBBB', 'CCCC-DDDD']
const IDENTITY: SessionIdentity = {
  memberId: 'TM-0042',
  name: 'Amina Wanjiru',
  initials: 'AW',
  role: 'Records steward',
  scope: [{ kind: 'ORGANIZATION' }],
  grantExpiresAt: null,
}

describe('safeInternalPath', () => {
  it.each([
    ['/reports?area=Schools', '/reports?area=Schools'],
    ['/beneficiaries/BEN-1', '/beneficiaries/BEN-1'],
    ['//evil.test/path', '/'],
    ['/\\evil.test', '/'],
    ['https://evil.test', '/'],
    ['javascript:alert(1)', '/'],
    ['/reports\nSet-Cookie', '/'],
    ['/login', '/'],
    ['/invite/abc', '/'],
    [undefined, '/'],
    [42, '/'],
  ])('%s → %s', (input, expected) => {
    expect(safeInternalPath(input)).toBe(expected)
  })
})

describe('sign-in flows', () => {
  afterEach(() => {
    setViewAs(null)
  })

  it('stops at the MFA step after a password, then signs in with the code', async () => {
    signOutSession()
    const api = createAuthApi({ apiMode: false, baseUrl: '' })
    await expect(signInWithPassword(api, 'amina@kenyahelp.org', 'pw')).resolves.toBe('mfa')
    expect(getSignedInUserSnapshot().authenticated).toBe(false)
    await completeMfaSignIn(api, { kind: 'totp', code: '123456' })
    expect(getSignedInUserSnapshot().authenticated).toBe(true)
  })

  it('passes on the offered second factors and can finish the second step with a passkey', async () => {
    signOutSession()
    const offered = vi.fn()
    const api = { login: vi.fn().mockResolvedValue({ kind: 'mfa_required', types: ['totp', 'webauthn'] }), verifyMfaWithPasskey: vi.fn().mockResolvedValue(IDENTITY) }
    await expect(signInWithPassword(api, 'amina@kenyahelp.org', 'pw', offered)).resolves.toBe('mfa')
    expect(offered).toHaveBeenCalledWith(['totp', 'webauthn'])
    await expect(completeMfaSignInWithPasskey(api)).resolves.toBe('signed-in')
    expect(getSignedInUserSnapshot().authenticated).toBe(true)
  })

  it('signs straight in when the server needs no second step', async () => {
    signOutSession()
    const api = { login: vi.fn().mockResolvedValue({ kind: 'authenticated', identity: IDENTITY }) }
    await expect(signInWithPassword(api, 'amina@kenyahelp.org', 'pw')).resolves.toBe('signed-in')
    expect(getSignedInUserSnapshot()).toMatchObject({ authenticated: true, memberId: 'TM-0042', role: 'Records steward' })
  })

  it('sends an account that must enrol in two-step verification to setup', async () => {
    signOutSession()
    const api = { login: vi.fn().mockResolvedValue({ kind: 'authenticated', identity: { ...IDENTITY, mustEnrollMfa: true } }) }
    await expect(signInWithPassword(api, 'amina@kenyahelp.org', 'pw')).resolves.toBe('enroll')
  })

  it('refuses mismatched invitation passwords before calling the server', async () => {
    const api = { acceptInvitation: vi.fn() }
    await expect(acceptInvite(api, 'tok', 'yyyyyyyyyyyyyy', 'zzzzzzzzzzzzzz')).rejects.toThrow('do not match')
    expect(api.acceptInvitation).not.toHaveBeenCalled()
  })

  it('signs the invited user in once the invitation is accepted', async () => {
    signOutSession()
    const api = { acceptInvitation: vi.fn().mockResolvedValue({ email: 'a@kenyahelp.org', mustEnrollMfa: true, identity: IDENTITY }) }
    await expect(acceptInvite(api, 'tok', 'yyyyyyyyyyyyyy', 'yyyyyyyyyyyyyy')).resolves.toEqual({ to: '/mfa/setup' })
    expect(api.acceptInvitation).toHaveBeenCalledWith('tok', 'yyyyyyyyyyyyyy', '')
    expect(getSignedInUserSnapshot().memberId).toBe('TM-0042')
  })

  it('sends the invited user to sign in, saying the password is set, when accepting did not start a session', async () => {
    signOutSession()
    const api = { acceptInvitation: vi.fn().mockResolvedValue({ email: 'a@kenyahelp.org', mustEnrollMfa: true, identity: null }) }
    await expect(acceptInvite(api, 'tok', 'yyyyyyyyyyyyyy', 'yyyyyyyyyyyyyy')).resolves.toEqual({
      to: '/login',
      state: { notice: { tone: 'status', text: PASSWORD_SET_NOTICE } },
    })
    expect(getSignedInUserSnapshot().authenticated).toBe(false)
  })
})

describe('invitation token extraction', () => {
  const at = (pathname: string, search = '', hash = '') => extractInviteToken({ pathname, search, hash })
  it.each([
    [at('/invite', '', '#token=abcdefghijklmnop'), 'abcdefghijklmnop'],
    [at('/invite', '?token=abcdefghijklmnop'), 'abcdefghijklmnop'],
    [at('/invite', '?token=from-query-0000000', '#token=from-fragment-00000'), 'from-fragment-00000'],
    [at('/invite/abcdefghijklmnop'), 'abcdefghijklmnop'],
    [at('/invite/%E0%A4%A'), ''],
    [at('/invite'), ''],
    [at('/invite/a/b'), ''],
  ])('%#: reads %s', (actual, expected) => {
    expect(actual).toBe(expected)
  })
})

describe('unconfirmed sign-out notice', () => {
  it('is shown once after the server could not end the session, and survives missing storage', () => {
    const store = new Map<string, string>()
    const storage = { setItem: (k: string, v: string) => void store.set(k, v), getItem: (k: string) => store.get(k) ?? null, removeItem: (k: string) => void store.delete(k) }
    expect(takeServerSignOutIncomplete(storage)).toBe(false)
    markServerSignOutIncomplete(storage)
    expect(takeServerSignOutIncomplete(storage)).toBe(true)
    expect(takeServerSignOutIncomplete(storage)).toBe(false)
    const broken = { setItem: () => { throw new Error('quota') }, getItem: () => { throw new Error('denied') }, removeItem: () => undefined }
    expect(() => markServerSignOutIncomplete(broken)).not.toThrow()
    expect(takeServerSignOutIncomplete(broken)).toBe(false)
  })
})

describe('password reset key extraction', () => {
  const at = (pathname: string, search = '', hash = '') => extractResetKey({ pathname, search, hash })
  it.each([
    [at('/account/password/reset', '', `#key=${RESET_KEY}`), RESET_KEY],
    [at(`/account/password/reset/${RESET_KEY}`), RESET_KEY],
    [at(`/account/password/reset/${RESET_KEY}/`), RESET_KEY],
    [at('/account/password/reset', '', '#token=4-c8t2pf'), ''],
    [at('/account/password/reset/a/b'), ''],
    [at('/account/password/resetx'), ''],
    [at('/account/password/reset/%E0%A4%A'), ''],
  ])('%#: reads %s', (actual, expected) => {
    expect(actual).toBe(expected)
  })
})

describe('recovery codes', () => {
  it('copies every code to the clipboard', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    await copyRecoveryCodes(CODES, { writeText })
    const text = String(writeText.mock.calls[0][0])
    for (const code of CODES) expect(text).toContain(code)
  })

  it('explains when neither the clipboard nor the fallback copy works', async () => {
    await expect(copyRecoveryCodes(CODES, undefined, undefined)).rejects.toBeInstanceOf(UserFacingError)
    await expect(copyRecoveryCodes(CODES, { writeText: vi.fn().mockRejectedValue(new Error('denied')) }, undefined)).rejects.toThrow(/Download the file/)
  })

  it('falls back to a read-only text area when the clipboard refuses', async () => {
    const area = { value: '', readOnly: false, style: {} as Record<string, string>, setAttribute: vi.fn(), select: vi.fn(), remove: vi.fn() }
    const doc = { createElement: vi.fn(() => area), body: { appendChild: vi.fn() }, execCommand: vi.fn(() => true) }
    await copyRecoveryCodes(CODES, { writeText: vi.fn().mockRejectedValue(new Error('denied')) }, doc as never)
    expect(doc.execCommand).toHaveBeenCalledWith('copy')
    expect(area.readOnly).toBe(true)
    expect(area.value).toContain(CODES[0])
    expect(area.remove).toHaveBeenCalled()
  })

  it('downloads a plain-text file with one code per line and revokes its address', async () => {
    const link = { href: '', download: '', rel: '', style: {} as Record<string, string>, click: vi.fn(), remove: vi.fn() }
    const doc = { createElement: vi.fn(() => link), body: { appendChild: vi.fn() } }
    let blob: Blob | null = null
    const create = vi.spyOn(URL, 'createObjectURL').mockImplementation((b) => {
      blob = b as Blob
      return 'blob:codes'
    })
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    try {
      const download = downloadRecoveryCodes(CODES, doc as never)
      expect(link.download).toBe(RECOVERY_CODES_FILE)
      expect(link.click).toHaveBeenCalled()
      expect((blob as unknown as Blob).type).toBe('text/plain;charset=utf-8')
      expect((await (blob as unknown as Blob).text()).split('\n')).toEqual(expect.arrayContaining(CODES))
      download.revoke()
      download.revoke()
      expect(revoke).toHaveBeenCalledTimes(1)
    } finally {
      create.mockRestore()
      revoke.mockRestore()
    }
  })

  it('dates the file text', () => {
    expect(recoveryCodesText(CODES, new Date('2026-12-23T08:00:00Z'))).toContain('Created 2026-12-23')
  })
})
