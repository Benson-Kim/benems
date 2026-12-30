import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import { signInSession, signOutSession } from '@/lib/session'
import { NotFound } from '@/pages/NotFound'
import { Settings } from '@/pages/Settings'
import { RequireRole } from './RequireRole'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))
vi.mock('react-router-dom', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-router-dom')>()),
  Navigate: ({ to }: { to: string }) => <output data-to={to} />,
}))

const signIn = (mustEnrollMfa: boolean, role = 'Technical operator') =>
  signInSession({ memberId: 'm-1', accountId: 'a-1', name: 'Tom Test', initials: 'TT', role, scope: [{ kind: 'ORGANIZATION' }], mustEnrollMfa })

const at = (path: string) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/unknown" element={<NotFound />} />
          <Route path="*" element={<RequireRole roles={['Technical operator']}><Settings /></RequireRole>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )

afterEach(signOutSession)

it('opens nothing but the set-up page to someone who still has to set up a second step', () => {
  signIn(true)
  expect(at('/settings')).toBe('<output data-to="/mfa/setup"></output>')
  expect(at('/mfa/setup')).not.toContain('data-to')
  signIn(false)
  expect(at('/settings')).not.toContain('data-to')
})

it('shows settings that are true for this account, and none of the examples', () => {
  signIn(false)
  const html = at('/settings')
  expect(html).toContain('href="/sessions"')
  expect(html).not.toContain('Last changed')
})

it('does not send someone who is signed in to the sign-in page', () => {
  signIn(false, 'External guest')
  expect(at('/unknown')).toContain('Go to your start page')
  expect(at('/unknown')).not.toContain('Sign in')
})
