import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  acceptInvite,
  completeMfaSignIn,
  copyRecoveryCodes,
  downloadRecoveryCodes,
  RECOVERY_CODES_FILE,
  recoveryCodesText,
  safeInternalPath,
  signInWithPassword,
} from './authFlows'
import { createAuthApi } from './authApi'
import { UserFacingError } from './errors'
import { getSignedInUserSnapshot, setViewAs, signOutSession, type SessionIdentity } from './session'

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

  it('signs straight in when the server needs no second step', async () => {
    signOutSession()
    const api = { login: vi.fn().mockResolvedValue({ status: 'authenticated', identity: IDENTITY }) }
    await expect(signInWithPassword(api, 'amina@kenyahelp.org', 'pw')).resolves.toBe('signed-in')
    expect(getSignedInUserSnapshot()).toMatchObject({ authenticated: true, memberId: 'TM-0042', role: 'Records steward' })
  })

  it('refuses mismatched invitation passwords before calling the server', async () => {
    const api = { acceptInvitation: vi.fn() }
    await expect(acceptInvite(api, 'tok', 'a-long-password', 'a-long-passw0rd')).rejects.toThrow('do not match')
    expect(api.acceptInvitation).not.toHaveBeenCalled()
  })

  it('signs the invited user in once the invitation is accepted', async () => {
    signOutSession()
    const api = { acceptInvitation: vi.fn().mockResolvedValue(IDENTITY) }
    await acceptInvite(api, 'tok', 'a-long-password', 'a-long-password')
    expect(api.acceptInvitation).toHaveBeenCalledWith('tok', 'a-long-password')
    expect(getSignedInUserSnapshot().memberId).toBe('TM-0042')
  })
})

describe('recovery codes', () => {
  it('copies every code to the clipboard', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    await copyRecoveryCodes(CODES, { writeText })
    const text = String(writeText.mock.calls[0][0])
    for (const code of CODES) expect(text).toContain(code)
  })

  it('explains when the clipboard is unavailable or refuses', async () => {
    await expect(copyRecoveryCodes(CODES, undefined)).rejects.toBeInstanceOf(UserFacingError)
    await expect(copyRecoveryCodes(CODES, { writeText: vi.fn().mockRejectedValue(new Error('denied')) })).rejects.toThrow(/Download the file/)
  })

  it('downloads a plain-text file with one code per line', async () => {
    const save = vi.fn()
    downloadRecoveryCodes(CODES, save)
    const [name, blob] = save.mock.calls[0] as [string, Blob]
    expect(name).toBe(RECOVERY_CODES_FILE)
    expect(name.endsWith('.txt')).toBe(true)
    expect(blob.type).toContain('text/plain')
    const lines = (await blob.text()).split('\n')
    expect(lines).toEqual(expect.arrayContaining(CODES))
  })

  it('dates the file text', () => {
    expect(recoveryCodesText(CODES, new Date('2026-12-23T08:00:00Z'))).toContain('Created 2026-12-23')
  })
})
