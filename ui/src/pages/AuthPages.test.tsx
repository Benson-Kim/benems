import { afterEach, describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { ActiveSessionsPage, InviteAcceptPage, LoginPage, MfaRecoveryPage, MfaSetupPage, RecoveryCodesPanel, RecoveryStatus } from './AuthPages'
import { createAuthApi } from '@/lib/authApi'
import { getSignedInUserSnapshot, setViewAs } from '@/lib/session'

function render(node: ReactNode, path = '/', client = new QueryClient()) {
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>
    </QueryClientProvider>,
  )
}

const mockApi = () => createAuthApi({ apiMode: false, baseUrl: '' })

describe('LoginPage', () => {
  it('offers a passkey, email and password, and a lost-device link', () => {
    const html = render(<LoginPage api={mockApi()} />, '/login')
    expect(html).toContain('Sign in with a passkey')
    expect(html).toContain('autoComplete="username webauthn"')
    expect(html).toContain('type="password"')
    expect(html).toContain('href="/mfa/recovery"')
    expect(html).not.toContain('Manage passkeys')
  })
})

describe('InviteAcceptPage', () => {
  const at = (path: string) =>
    render(
      <Routes>
        <Route path="/invite/:token" element={<InviteAcceptPage api={mockApi()} />} />
      </Routes>,
      path,
    )

  it('disables the form for a malformed token', () => {
    const html = at('/invite/bad%20token')
    expect(html).toContain('invalid or incomplete')
    expect(html).toMatch(/<button[^>]*type="submit"[^>]*disabled=""/)
  })

  it('asks for a 12+ character password on a well-formed token', () => {
    const html = at('/invite/tok-abc123')
    expect(html).toContain('New password (12+ characters)')
    expect(html).toContain('minLength="12"')
    expect(html).not.toMatch(/<button[^>]*type="submit"[^>]*disabled=""/)
  })
})

describe('MfaSetupPage', () => {
  afterEach(() => setViewAs(null))

  it('shows the setup key, the code input and the passkey form once setup loads', async () => {
    const api = mockApi()
    const client = new QueryClient()
    client.setQueryData(['totp-setup', getSignedInUserSnapshot().memberId], await api.getTotpSetup())
    const html = render(<MfaSetupPage api={api} />, '/mfa/setup', client)
    expect(html).toContain('Setup key')
    expect(html).toMatch(/[A-Z2-7]{4} [A-Z2-7]{4}/)
    expect(html).toContain('href="otpauth://totp/')
    expect(html).toContain('Then enter the 6-digit code it shows')
    expect(html).toContain('Register a passkey')
    expect(html).toContain('Create new recovery codes')
  })
})

describe('RecoveryCodesPanel', () => {
  it('lists every code with copy and .txt download, and waits for acknowledgement', () => {
    const codes = ['AAAA-BBBB', 'CCCC-DDDD', 'EEEE-FFFF']
    const html = render(<RecoveryCodesPanel codes={codes} onDone={() => undefined} />)
    for (const code of codes) expect(html).toContain(`<li>${code}</li>`)
    expect(html).toContain('Copy to clipboard')
    expect(html).toContain('Download .txt')
    expect(html).toContain('I have saved these codes somewhere safe.')
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Done<\/button>/)
  })
})

describe('MFA recovery', () => {
  it('renders the request form', () => {
    const html = render(<MfaRecoveryPage api={mockApi()} />, '/mfa/recovery')
    expect(html).toContain('Account email')
    expect(html).toContain('Request recovery')
  })

  it('shows approval progress, then the cooling-off end', () => {
    const waiting = render(<RecoveryStatus status={{ state: 'awaiting_approval', approvalsRequired: 2, approvalsReceived: 1, coolingOffHours: 24, coolingOffEndsAt: null }} />)
    expect(waiting).toContain('1 of 2 received')
    const cooling = render(<RecoveryStatus status={{ state: 'cooling_off', approvalsRequired: 2, approvalsReceived: 2, coolingOffHours: 24, coolingOffEndsAt: null }} />)
    expect(cooling).toContain('24-hour wait')
  })
})

describe('ActiveSessionsPage', () => {
  afterEach(() => setViewAs(null))

  it('lists sessions with a sign-out button for every other device, and none for this one', async () => {
    const api = mockApi()
    const client = new QueryClient()
    client.setQueryData(['active-sessions', getSignedInUserSnapshot().memberId], await api.listSessions())
    const html = render(<ActiveSessionsPage api={api} />, '/sessions', client)
    expect(html).toContain('This device')
    expect(html).toContain('aria-label="Sign out Phone browser"')
    expect(html).toContain('aria-label="Sign out Office laptop"')
    expect(html).not.toContain('aria-label="Sign out This browser"')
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
