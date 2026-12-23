import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { RequireRole } from './RequireRole'
import { setViewAs, signInSession, signOutSession } from '@/lib/session'

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-router-dom')>()
  return {
    ...actual,
    Navigate: ({ to, state }: { to: string; state?: { from?: string } }) => <output data-to={to} data-from={state?.from ?? ''} />,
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
})
