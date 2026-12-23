import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { RequireRole } from './RequireRole'
import { grantExpiryDelay, MAX_TIMER_MS } from './useGrantExpiry'
import { setSessionLoading, setViewAs, signInSession, signOutSession } from '@/lib/session'

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-router-dom')>()
  return {
    ...actual,
    Navigate: ({ to, state }: { to: string; state?: { from?: { pathname: string; search: string; hash: string } } }) => (
      <output data-to={to} data-from={state?.from ? `${state.from.pathname}${state.from.search}${state.from.hash}` : ''} />
    ),
  }
})

const render = (path: string, roles: readonly string[] = ['Records steward']) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <RequireRole roles={roles}>
          <p>secret page</p>
        </RequireRole>
      </MemoryRouter>
    </QueryClientProvider>,
  )

const renderWith = (path: string, props: { requiredScope?: 'ORGANIZATION'; action?: 'settings.reset' }) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <RequireRole roles={['Records steward']} {...props}>
          <p>secret page</p>
        </RequireRole>
      </MemoryRouter>
    </QueryClientProvider>,
  )

const steward = (grantExpiresAt: string | null) =>
  signInSession({ memberId: 'TM-0042', name: 'Amina Wanjiru', initials: 'AW', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt })

describe('RequireRole', () => {
  afterEach(() => {
    setViewAs(null)
  })

  it('sends a signed-out user to /login and remembers the internal page', () => {
    signOutSession()
    const html = render('/beneficiaries?school=MMDSS')
    expect(html).toContain('data-to="/login"')
    expect(html).toContain('data-from="/beneficiaries?school=MMDSS"')
    expect(html).not.toContain('secret page')
  })

  it('denies an expired grant instead of showing the page', () => {
    steward('2020-01-01T00:00:00Z')
    const html = render('/reports')
    expect(html).toContain('Your access has expired')
    expect(html).toContain('Request renewal')
    expect(html).not.toContain('secret page')
  })

  it('shows the page for a permitted role with a live grant', () => {
    steward('2099-01-01T00:00:00Z')
    expect(render('/reports')).toContain('secret page')
  })

  it('denies a role outside the list with role guidance', () => {
    steward(null)
    const html = render('/settings', ['Technical operator'])
    expect(html).toContain('Your role does not include this page')
    expect(html).not.toContain('secret page')
  })

  it('renders a neutral status and none of the page while the session is loading', () => {
    setSessionLoading()
    const html = render('/reports')
    expect(html).toContain('Checking your session')
    expect(html).not.toContain('secret page')
  })

  it('keeps the hash when remembering the page', () => {
    signOutSession()
    expect(render('/beneficiaries/BEN-1?tab=family#notes')).toContain('data-from="/beneficiaries/BEN-1?tab=family#notes"')
  })

  it('never remembers a sign-in page as the place to return to', () => {
    signOutSession()
    const html = render('/invite/abcdefghijklmnopq')
    expect(html).toContain('data-to="/login"')
    expect(html).toContain('data-from=""')
  })

  it('never starts a session with an unreadable grant expiry', () => {
    signOutSession()
    expect(() => steward('not a date')).toThrow()
    expect(render('/reports')).not.toContain('secret page')
  })

  it('denies when a required scope or permission is missing', () => {
    signInSession({ memberId: 'TM-7', name: 'Liz Otieno', initials: 'LO', role: 'Records steward', scope: [{ kind: 'SCHOOL', schoolName: 'Moi Girls' }], grantExpiresAt: null })
    expect(renderWith('/reports', { requiredScope: 'ORGANIZATION' })).toContain('outside your scope')
    expect(renderWith('/reports', { action: 'settings.reset' })).toContain('Your role does not include this page')
  })
})

describe('grant expiry timer', () => {
  const now = Date.parse('2026-12-23T10:00:00Z')

  it('caps a grant more than 24.85 days away at the largest timer delay', () => {
    expect(grantExpiryDelay('2027-03-01T00:00:00Z', now)).toBe(MAX_TIMER_MS)
    expect(MAX_TIMER_MS).toBe(2 ** 31 - 1)
  })

  it('waits exactly until a near expiry', () => {
    expect(grantExpiryDelay('2026-12-23T10:05:00Z', now)).toBe(5 * 60_000)
  })

  it('sets no timer for a grant that never lapses, has lapsed, or is unreadable', () => {
    expect(grantExpiryDelay(null, now)).toBeNull()
    expect(grantExpiryDelay('2026-12-23T09:59:59Z', now)).toBeNull()
    expect(grantExpiryDelay('soon', now)).toBeNull()
  })
})
