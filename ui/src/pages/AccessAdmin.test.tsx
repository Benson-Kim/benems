import { afterEach, describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { GranteeField } from '@/components/access/GranteeField'
import type { Person } from '@/lib/accountPerson'
import { AccessAdminPage } from './AccessAdmin'
import { AccessRequestsPage } from './AccessRequests'
import { MyAccessRequestsPage } from './MyAccessRequests'
import { createAccessAdminApi, toGrant, type Invitation, type Page, type RoleGrant } from '@/lib/accessAdmin'
import type { AccessRequest, AuthApi } from '@/lib/authApi'
import type { DutyScope } from '@/lib/missionTypes'
import { signInSession, signOutSession } from '@/lib/session'

const PERSON = '3f2b8c1e-6a4d-4e2b-9c1f-0a1b2c3d4e5f'
const api = createAccessAdminApi({ apiMode: false, baseUrl: '' })

const grant = (over: Record<string, unknown> = {}): RoleGrant =>
  toGrant({
    id: 'g-1',
    user_id: PERSON,
    user_name: 'Baraka Example',
    user_email: 'baraka@example.org',
    role: 'Retreat coordinator',
    scope_type: 'RETREAT_DAY',
    scope_id: 'r-1',
    scope_ref: 'Day <b>1</b>',
    include_descendants: false,
    parent_event_id: 'e-1',
    parent_event_ref: 'Easter Retreat',
    sensitivity_tier: 'standard',
    has_safeguarding_grant: false,
    valid_from: '2026-01-01T00:00:00Z',
    valid_until: null,
    revoked_at: null,
    created_at: '2026-01-01T00:00:00Z',
    ...over,
  })

const everywhere: DutyScope[] = [{ kind: 'ORGANIZATION' }]

function render(role: string, url: string | { pathname: string; search: string; state: unknown }, seed: (client: QueryClient) => void, scope = everywhere) {
  signInSession({ memberId: 'TM-0001', name: 'Amina Wanjiru', initials: 'AW', role, scope, grantExpiresAt: null })
  const client = new QueryClient()
  seed(client)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[url]}>
        <AccessAdminPage api={api} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => signOutSession())

describe('AccessAdminPage', () => {
  it('lists grants with the retreat’s event, as text, and offers grant and revoke to an access administrator', () => {
    const html = render('Access administrator', '/access', (c) => c.setQueryData<Page<RoleGrant>>(['access-grants', '', 0], { rows: [grant()], hasMore: false }))
    expect(html).toContain('Retreat day: Day &lt;b&gt;1&lt;/b&gt; (Easter Retreat)')
    expect(html).not.toContain('<b>1</b>')
    expect(html).toContain('Grant a role')
    expect(html).toContain('>Revoke<')
    expect(html).toContain('Baraka Example')
    expect(html).toContain('baraka@example.org')
    expect(html).not.toContain(PERSON)
    expect(html).toContain('placeholder="Name or email"')
  })

  it('shows grants read-only to a technical operator, and offers no revoke on a revoked grant', () => {
    const html = render('Technical operator', '/access', (c) =>
      c.setQueryData<Page<RoleGrant>>(['access-grants', '', 0], { rows: [grant({ revoked_at: '2026-02-01T00:00:00Z', user_email: null })], hasMore: false }),
    )
    expect(html).toContain('Revoked')
    expect(html).toContain('Baraka Example')
    expect(html).not.toContain('Name or email')
    expect(html).not.toContain('Grant a role')
    expect(html).not.toContain('>Revoke<')
  })

  it('filters to the person an access request came from', () => {
    const visit = { pathname: '/access', search: `?tab=grants&grantTo=${PERSON}`, state: { name: 'Baraka Example', email: 'baraka@example.org' } }
    const html = render('Access administrator', visit, (c) => c.setQueryData<Page<RoleGrant>>(['access-grants', PERSON, 0], { rows: [], hasMore: false }))
    expect(html).toContain('This person holds no grants.')
    expect(html).toContain('Choose someone other than Baraka Example')
  })

  it('lists open invitations with how long the link works, and a next page when the server sent a full one', () => {
    const invitation: Invitation = {
      id: 'i-1',
      email: 'new.person@example.org',
      intendedRole: 'School liaison',
      scopeType: 'SCHOOL',
      scopeId: 's-1',
      scopeRef: 'Moi Girls',
      includeDescendants: false,
      parentEventId: null,
      parentEventRef: '',
      sensitivityTier: 'standard',
      invitedById: null,
      createdAt: '',
      expiresAt: '2999-01-01T00:00:00Z',
      consumedAt: null,
      revokedAt: null,
      emailState: 'not_sent',
    }
    const html = render('Access administrator', '/access?tab=invitations', (c) => c.setQueryData<Page<Invitation>>(['access-invitations', 0], { rows: [invitation], hasMore: true }))
    expect(html).toContain('School liaison · School: Moi Girls')
    expect(html).toContain('link works until')
    expect(html).toContain('The email could not be sent.')
    expect(html).toContain('Invite someone')
    expect(html).toMatch(/<button[^>]*>Next<\/button>/)
  })

  it('lists registered retreats with their event, and lets only access administrators register', () => {
    const rows = [{ id: 'r-1', kind: 'EVENT' as const, name: 'Easter Retreat', parentId: null, parentName: '', createdAt: '' }]
    const seed = (c: QueryClient) => c.setQueryData(['access-scopes', 'page', 'EVENT', 0], { rows, hasMore: false })
    expect(render('Access administrator', '/access?tab=scopes', seed)).toContain('>Register<')
    const readOnly = render('Leadership coordinator', '/access?tab=scopes', seed)
    expect(readOnly).toContain('Easter Retreat')
    expect(readOnly).not.toContain('>Register<')
  })
})

describe('somebody who gives access in one place only', () => {
  const field = (scope: DutyScope[], value: Person | null = null) => {
    signInSession({ memberId: 'TM-0001', name: 'Amina', initials: 'AW', role: 'Access administrator', scope, grantExpiresAt: null })
    return renderToStaticMarkup(<GranteeField api={api} value={value} disabled={false} onChange={() => undefined} />)
  }
  const oneSchool: DutyScope[] = [{ kind: 'SCHOOL', schoolName: 'Moi Girls' }]
  const person = { id: PERSON, name: 'Baraka Example', email: '' }

  it('enters the account id, because the search is for the whole organization', () => {
    for (const scope of [oneSchool, [{ kind: 'EVENT', eventId: 'e-1' }] as DutyScope[]]) {
      expect(field(scope)).toMatch(/<label[^>]*>Account id<\/label><input/)
      expect(field(scope)).not.toContain('>Find<')
      expect(field(scope, person)).toContain(`value="${PERSON}"`)
    }
    expect(field(everywhere)).toContain('>Find<')
    expect(field(everywhere)).not.toContain('Account id')
  })

  it('may still give a role, and is offered no search it would be refused', () => {
    const seed = (c: QueryClient) => c.setQueryData<Page<RoleGrant>>(['access-grants', '', 0], { rows: [grant()], hasMore: false })
    const html = render('Access administrator', '/access', seed, oneSchool)
    expect(html).toContain('Grant a role')
    expect(html).not.toContain('Show one person')
    expect(html).toContain('Choose a name in the list')
    expect(render('Access administrator', '/access', () => undefined, oneSchool)).not.toContain('Choose a name in the list')
    expect(render('Access administrator', '/access', seed)).toContain('Show one person')
  })

  it('shows the account id of a chosen person, which other pages ask for', () => {
    const seed = (c: QueryClient) => c.setQueryData<Page<RoleGrant>>(['access-grants', PERSON, 0], { rows: [grant()], hasMore: false })
    expect(render('Access administrator', `/access?tab=grants&grantTo=${PERSON}`, seed)).toMatch(new RegExp(`Account id: <span[^>]*>${PERSON}<`))
  })
})

describe('links between access pages', () => {
  const request: AccessRequest = {
    id: 'AR-1',
    requesterId: PERSON,
    requesterName: 'Baraka Example',
    requesterEmail: 'baraka@example.org',
    kind: 'access',
    reason: 'Needs the retreat roster',
    path: '/events',
    refusal: 'role-denied',
    status: 'resolved',
    decidedById: null,
    decisionNote: 'Approved by the board',
    createdAt: '2026-12-23T09:00:00Z',
    decidedAt: '2026-12-23T10:00:00Z',
  }

  it('offers a grant for the requester of a resolved request', () => {
    signInSession({ memberId: 'TM-0001', name: 'Amina', initials: 'AW', role: 'Access administrator', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
    const client = new QueryClient()
    client.setQueryData(['access-requests', 'TM-0001', 'submitted'], [request])
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <AccessRequestsPage api={{ listAccessRequests: async () => [], decideAccessRequest: async () => request } as Pick<AuthApi, 'listAccessRequests' | 'decideAccessRequest'>} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(html).toContain(`href="/access?tab=grants&amp;grantTo=${PERSON}"`)
  })

  it('shows a person their own requests with the decision note', () => {
    signInSession({ memberId: 'TM-0009', name: 'Grace', initials: 'GN', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
    const client = new QueryClient()
    client.setQueryData(['my-access-requests', 'TM-0009', 0], { rows: [request], hasMore: false })
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <MyAccessRequestsPage api={{ listMyAccessRequests: async () => ({ rows: [], hasMore: false }) }} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(html).toContain('Resolved')
    expect(html).toContain('Approved by the board')
  })
})
