import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { ActiveSessionsPage, InviteAcceptPage, LoginPage, MfaRecoveryPage, PasswordForgottenPage, PasswordResetPage, MfaSetupPage, RECOVERY_SAVED_CONFIRMATION, RecoveryCodesPanel } from './AuthPages'
import { QrCodeSvg } from '@/components/auth/QrCodeSvg'
import { createAuthApi, INVITATION_REFUSED, RESET_REFUSED } from '@/lib/authApi'
import { downloadRecoveryCodes, scrubInviteAddress } from '@/lib/authFlows'
import { can } from '@/lib/permissions'
import { getSignedInUserSnapshot, setViewAs, signInSession, signOutSession } from '@/lib/session'

function render(node: ReactNode, path = '/', client = new QueryClient()) {
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>
    </QueryClientProvider>,
  )
}

const mockApi = () => createAuthApi({ apiMode: false, baseUrl: '' })
const TOKEN = 'invitationinvitation'
const submitDisabled = /<button[^>]*type="submit"[^>]*disabled=""/

describe('LoginPage', () => {
  it('offers a passkey, email and password, and a lost-device link, but no setup link', () => {
    signOutSession()
    const html = render(<LoginPage api={mockApi()} />, '/login')
    expect(html).toContain('Sign in with a passkey')
    expect(html).toContain('autoComplete="username webauthn"')
    expect(html).toContain('type="password"')
    expect(html).toContain('href="/mfa/recovery"')
    expect(html).toContain('href="/account/password/forgotten"')
    expect(html).not.toContain('href="/mfa/setup"')
  })
})

describe('LoginPage notices', () => {
  it('sends a visitor who is already signed in straight on', () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    expect(render(<LoginPage api={mockApi()} />, '/login')).not.toContain('Sign in with a passkey')
  })

  it('shows a notice handed over by another page as text', () => {
    signOutSession()
    const html = renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={[{ pathname: '/login', state: { notice: { tone: 'status', text: 'Your password has been changed. <b>' } } }]}>
          <LoginPage api={mockApi()} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(html).toContain('role="status"')
    expect(html).toContain('Your password has been changed. &lt;b&gt;')
  })
})

describe('PasswordForgottenPage', () => {
  it('asks for the address only, and links back to sign in', () => {
    const html = render(<PasswordForgottenPage api={mockApi()} />, '/account/password/forgotten')
    expect(html).toContain('Email me a link')
    expect(html).not.toContain('type="password"')
    expect(html).toContain('href="/login"')
  })
})

describe('PasswordResetPage', () => {
  // Joined at run time so the secret scan does not read a test value as a real key
  const KEY = ['4', 'c8t2pf', 'abc123'].join('-')
  const at = (path: string) =>
    render(
      <Routes>
        <Route path="/account/password/reset" element={<PasswordResetPage api={mockApi()} />} />
        <Route path="/account/password/reset/:key" element={<PasswordResetPage api={mockApi()} />} />
      </Routes>,
      path,
    )

  it.each([`/account/password/reset#key=${KEY}`, `/account/password/reset/${KEY}`])('accepts the key from %s without showing it', (path) => {
    const html = at(path)
    expect(html).toContain('New password (12+ characters)')
    expect(html).not.toMatch(submitDisabled)
    expect(html).not.toContain(KEY)
  })

  it.each(['/account/password/reset', '/account/password/reset#key=bad%20key'])('shows the uniform refusal and disables the form for %s', (path) => {
    const html = at(path)
    expect(html).toContain(RESET_REFUSED)
    expect(html).toContain('href="/account/password/forgotten"')
    expect(html).toMatch(submitDisabled)
  })
})

describe('InviteAcceptPage', () => {
  const at = (path: string) =>
    render(
      <Routes>
        <Route path="/invite" element={<InviteAcceptPage api={mockApi()} />} />
        <Route path="/invite/:token" element={<InviteAcceptPage api={mockApi()} />} />
      </Routes>,
      path,
    )

  it.each([`/invite#token=${TOKEN}`, `/invite?token=${TOKEN}`, `/invite/${TOKEN}`])('accepts the token from %s', (path) => {
    const html = at(path)
    expect(html).toContain('New password (12+ characters)')
    expect(html).toContain('minLength="12"')
    expect(html).not.toMatch(submitDisabled)
    expect(html).not.toContain(TOKEN)
  })

  it.each(['/invite', '/invite/bad%20token', '/invite#token=short'])('shows the uniform refusal and disables the form for %s', (path) => {
    const html = at(path)
    expect(html).toContain(INVITATION_REFUSED)
    expect(html).toMatch(submitDisabled)
  })

  it('scrubs the token from the address bar and keeps the history state', () => {
    const state = { usr: null, key: 'k1', idx: 3 }
    const replaceState = vi.fn()
    const win = (pathname: string, search = '', hash = '') => ({ location: { pathname, search, hash }, history: { state, replaceState } })
    expect(scrubInviteAddress(win('/invite', '', `#token=${TOKEN}`), '/invite')).toBe(true)
    expect(replaceState).toHaveBeenLastCalledWith(state, '', '/invite')
    expect(scrubInviteAddress(win(`/invite/${TOKEN}`), '/invite')).toBe(true)
    expect(scrubInviteAddress(win('/invite', `?token=${TOKEN}`), '/invite')).toBe(true)
    replaceState.mockClear()
    expect(scrubInviteAddress(win('/invite'), '/invite')).toBe(false)
    expect(replaceState).not.toHaveBeenCalled()
  })
})

describe('MfaSetupPage', () => {
  afterEach(() => setViewAs(null))

  it('creates no authenticator secret until asked', () => {
    const api = mockApi()
    const getTotpSetup = vi.spyOn(api, 'getTotpSetup')
    const viewRecoveryCodes = vi.spyOn(api, 'viewRecoveryCodes')
    const html = render(<MfaSetupPage api={api} />, '/mfa/setup')
    expect(html).toContain('Set up an authenticator app')
    expect(html).not.toContain('Setup key')
    expect(html).toContain('Register a passkey')
    expect(html).toContain('Create new recovery codes')
    expect(getTotpSetup).not.toHaveBeenCalled()
    expect(viewRecoveryCodes).not.toHaveBeenCalled()
  })

  it.each([true, false])('offers no authenticator app setup when a passkey is required (still enrolling: %s)', (mustEnrollMfa) => {
    signInSession({ memberId: 'TM-0042', name: 'Amina Wanjiru', initials: 'AW', role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }], requiresPasskey: true, mustEnrollMfa })
    const html = render(<MfaSetupPage api={mockApi()} />, '/mfa/setup')
    expect(html).not.toContain('Set up an authenticator app')
    expect(html).toContain('Register a passkey')
    expect(html).toContain('Create new recovery codes')
  })

  it('says what is already set up, and offers no second authenticator app', () => {
    signInSession({ memberId: 'TM-1', name: 'Amina Wanjiru', initials: 'AW', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    const client = new QueryClient()
    client.setQueryData(['sign-in-methods'], { hasApp: true, passkeys: ['Work laptop', 'Phone'], codesLeft: 1 })
    const html = render(<MfaSetupPage api={mockApi()} />, '/mfa/setup', client)
    expect(html).toContain('Your authenticator app is on.')
    expect(html).not.toContain('Set up an authenticator app')
    expect(html).toContain('Registered: Work laptop, Phone')
    expect(html).toContain('1 code is left.')
  })

  it('draws the setup QR code locally as SVG', async () => {
    const setup = await mockApi().getTotpSetup()
    const html = renderToStaticMarkup(<QrCodeSvg value={setup.otpauthUrl ?? ''} label="Setup QR" />)
    expect(html).toMatch(/^<svg role="img" aria-label="Setup QR"/)
    expect(html).toMatch(/<path d="M\d+ \d+h1v1h-1z/)
    expect(html).not.toContain('<img')
    expect(html).not.toContain('http')
  })
})

describe('RecoveryCodesPanel', () => {
  afterEach(() => setViewAs(null))

  it('lists every code with copy and .txt download, and waits for acknowledgement', () => {
    const codes = ['AAAA-BBBB', 'CCCC-DDDD', 'EEEE-FFFF']
    const html = render(<RecoveryCodesPanel codes={codes} onDone={() => undefined} />)
    for (const code of codes) expect(html).toContain(`<li>${code}</li>`)
    expect(html).toContain('Copy to clipboard')
    expect(html).toContain('Download .txt')
    expect(html).toContain(RECOVERY_SAVED_CONFIRMATION)
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Done<\/button>/)
  })

  it('lets a graduate, who has no export permission, save their own codes', () => {
    setViewAs({ role: 'Graduate', scope: [] })
    expect(can(getSignedInUserSnapshot(), 'export.request')).toBe(false)
    const link = { href: '', download: '', rel: '', style: {}, click: vi.fn(), remove: vi.fn() }
    const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:codes')
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    try {
      const download = downloadRecoveryCodes(['AAAA-BBBB'], { createElement: () => link, body: { appendChild: vi.fn() } } as never)
      expect(link.click).toHaveBeenCalled()
      expect(link.download).toBe('benems-recovery-codes.txt')
      download.revoke()
      expect(revoke).toHaveBeenCalledWith('blob:codes')
    } finally {
      create.mockRestore()
      revoke.mockRestore()
    }
  })
})

describe('MfaRecoveryPage', () => {
  afterEach(() => setViewAs(null))

  it('tells a signed-out person to contact an administrator and offers no self-service form', () => {
    signOutSession()
    const html = render(<MfaRecoveryPage api={mockApi()} />, '/mfa/recovery')
    expect(html).toContain('Contact an administrator')
    expect(html).not.toContain('<form')
  })

  it('shows staff without the recovery permission the same guidance', () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    expect(render(<MfaRecoveryPage api={mockApi()} />, '/mfa/recovery')).toContain('Contact an administrator')
  })

  it('gives an administrator the dual-control request screen', () => {
    setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
    const html = render(<MfaRecoveryPage api={mockApi()} />, '/mfa/recovery')
    expect(html).toContain('Account recovery')
    expect(html).toContain('Open recovery request')
    expect(html).toContain('A different administrator must approve it')
  })
})

describe('ActiveSessionsPage', () => {
  afterEach(() => setViewAs(null))

  it('lists sessions with a sign-out button for every device, this one included', async () => {
    const api = mockApi()
    const client = new QueryClient()
    client.setQueryData(['active-sessions', getSignedInUserSnapshot().memberId], await api.listSessions())
    const html = render(<ActiveSessionsPage api={api} />, '/sessions', client)
    expect(html).toContain('This device')
    expect(html).toContain('Privileged')
    expect(html).toContain('aria-label="Sign out Phone browser"')
    expect(html).toContain('aria-label="Sign out Office laptop"')
    expect(html).toContain('aria-label="Sign out this device"')
    expect(html).toContain('Sign out other sessions')
  })

  it('reflects a revoked session after reload', async () => {
    const api = mockApi()
    await api.revokeSession('SES-PHONE')
    const client = new QueryClient()
    client.setQueryData(['active-sessions', getSignedInUserSnapshot().memberId], await api.listSessions())
    const html = render(<ActiveSessionsPage api={api} />, '/sessions', client)
    expect(html).not.toContain('Phone browser')
    expect(html).toContain('Office laptop')
  })

  it('shows a loading state before sessions arrive', () => {
    expect(render(<ActiveSessionsPage api={mockApi()} />, '/sessions')).toContain('Loading sessions')
  })
})
