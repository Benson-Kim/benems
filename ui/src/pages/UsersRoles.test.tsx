import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { fetchRoles, fetchUsers, fetchUserSummary } from '@/lib/users'
import { UsersRoles } from './UsersRoles'

vi.mock('@/lib/apiMode', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/apiMode')>()), isServerApiMode: true }))

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ memberId: 'TM-1', name: 'Amani Test', initials: 'AT', role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
})
afterEach(() => signOutSession())

it('shows no sample people beside the server’s own, and leads to the pages that are real', async () => {
  const client = new QueryClient()
  const firstPage = { search: '', role: 'all', status: 'all', page: 1, pageSize: 10, sort: null } as const
  const sample = await fetchUsers(firstPage)
  client.setQueryData(['users', firstPage], sample)
  client.setQueryData(['user-summary'], await fetchUserSummary())
  client.setQueryData(['roles'], await fetchRoles())
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <UsersRoles />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  expect(sample.rows.length).toBeGreaterThan(0)
  for (const { name } of sample.rows) expect(html).not.toContain(name)
  expect(html).not.toContain('Active users')
  expect(html).toContain('Not available yet')
  expect(html).toContain('href="/access?tab=grants"')
  expect(html).toContain('href="/access?tab=invitations"')
})
