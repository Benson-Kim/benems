import { afterEach, describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { AccessRequestsPage } from './AccessRequests'
import { refusalLabel } from '@/lib/accessDenial'
import type { AccessRequest, AuthApi } from '@/lib/authApi'
import { signInSession, signOutSession } from '@/lib/session'

const request = (over: Partial<AccessRequest>): AccessRequest => ({
  id: 'AR-1',
  requesterId: 'TM-0007',
  kind: 'renewal',
  reason: 'Still running term reports',
  path: '/reports',
  refusal: 'grant-expired',
  status: 'submitted',
  decidedById: null,
  decisionNote: '',
  createdAt: '2026-12-23T09:00:00Z',
  decidedAt: null,
  ...over,
})

const api = { listAccessRequests: async () => [], decideAccessRequest: async () => request({}) } as Pick<AuthApi, 'listAccessRequests' | 'decideAccessRequest'>

function render(memberId: string, role: string, rows: AccessRequest[]) {
  signInSession({ memberId, name: 'Amina Wanjiru', initials: 'AW', role, scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
  const client = new QueryClient()
  client.setQueryData(['access-requests', memberId, 'submitted'], rows)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AccessRequestsPage api={api} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => signOutSession())

describe('AccessRequestsPage', () => {
  it('lets an access administrator decide someone else’s request, and shows the requester’s words as text', () => {
    const html = render('TM-0001', 'Access administrator', [request({ reason: '<img src=x onerror=alert(1)>', path: '/x"><script>' })])
    expect(html).toContain('Resolve')
    expect(html).toContain('Decline')
    expect(html).toContain('Your access has expired')
    expect(html).not.toContain('<img src=x')
    expect(html).not.toContain('<script>')
    expect(html).toContain('&lt;img src=x onerror=alert(1)&gt;')
  })

  it('hides decisions on your own request', () => {
    const html = render('TM-0007', 'Access administrator', [request({})])
    expect(html).not.toContain('>Resolve<')
    expect(html).toContain('another administrator decides it')
  })

  it('shows requests read-only to a role that may only view them', () => {
    const html = render('TM-0003', 'Technical operator', [request({})])
    expect(html).toContain('Still running term reports')
    expect(html).not.toContain('>Resolve<')
  })

  it('says when nothing is waiting', () => {
    expect(render('TM-0001', 'Access administrator', [])).toContain('No access requests are waiting.')
  })
})

describe('refusalLabel', () => {
  it('names a known refusal and leaves anything else as plain text', () => {
    expect(refusalLabel('out-of-scope')).toBe('This record is outside your scope')
    expect(refusalLabel('toString')).toBe('toString')
  })
})
