import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { NotFoundError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import { stubServer } from '@/lib/testServer'
import { workspacesKeys } from './api/keys'
import { createWorkspacesApi } from './api/workspacesApi'
import type { CollaborationLink, Motion, OwnWorkspace, Workspace } from './api/types'
import { removalConsequence } from './model/words'
import { CommitteeRecordPage, CommitteesPage, WorkspacePage } from './index'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

type Keys = ReturnType<typeof workspacesKeys>
type Fill = (client: QueryClient, keys: Keys) => void

const own = (change: Partial<OwnWorkspace> = {}): OwnWorkspace => ({
  grant_id: 'g-1', role: 'Committee member', workspace_id: 'w-1', code: 'AUDIT', slug: 'audit', name: 'Audit committee', governance_kind: 'standing_committee', is_safeguarding_compartment: false, office: 'member', voting_member: true, is_guest: false, valid_until: null, archived_at: null, ...change,
})
const aCommittee = (change: Partial<Workspace> = {}): Workspace => ({
  id: 'w-1', version: 1, code: 'AUDIT', slug: 'audit', name: 'Audit committee', governance_kind: 'standing_committee', parent_workspace_id: null, charter_summary: 'Checks the books', quorum_count: 3, requires_dual_control_finance: true, is_safeguarding_compartment: false, default_sensitivity_tier: 'restricted', mandate_valid_until: null, archived_at: null, archive_reason: '', created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z', ...change,
})
const aMotion = (change: Partial<Motion> = {}): Motion => ({
  id: 'm-1', version: 2, workspace_id: 'w-1', title: 'Adopt the plan', body: '', category: 'general', threshold: 'simple', status: 'open', tally: { in_favour: 1, against: 0, abstained: 0 }, is_shared: false, moved_by_id: 'a-2', moved_by_name: 'Juma', finalized_by_name: null, finalized_at: null, own_choice: null, recused_ids: [], created_at: '2026-01-01T00:00:00Z', ...change,
})
const aLink = (change: Partial<CollaborationLink> = {}): CollaborationLink => ({
  id: 'l-1', version: 1, link_type: 'resource', source_committee_id: 'w-1', source_name: 'Audit committee', target_committee_id: 'w-2', target_name: 'Schools committee', resource_type: 'committee_motion', resource_id: 'm-1', purpose: 'They plan it too', status: 'proposed', proposed_by_id: 'a-2', approved_by_source_id: null, accepted_by_target_id: null, expires_at: '2099-01-01T00:00:00Z', revoked_at: null, revocation_reason: '', motion: null, window: null, created_at: '2026-01-01T00:00:00Z', ...change,
})
const pageOf = <T,>(...items: T[]) => ({ pages: [{ items, next_cursor: null }], pageParams: [null] })

const OVERSEERS = ['System Admin', 'Leadership coordinator']
const signIn = (role: string, activeGrantId = 'g-1') =>
  signInSession({ memberId: 'm-1', accountId: 'a-1', name: 'Amani Test', initials: 'AT', role, scope: OVERSEERS.includes(role) ? [{ kind: 'ORGANIZATION' }] : [], activeGrantId })

function render(link: string, fill: Fill = () => undefined) {
  const client = new QueryClient()
  fill(client, workspacesKeys(signedInUser))
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[link]}>
        <Routes>
          <Route path="/committees" element={<CommitteesPage />} />
          <Route path="/committees/:workspaceId" element={<CommitteeRecordPage />} />
          <Route path="/w/:workspaceSlug/:page?" element={<WorkspacePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const inside = (seat: OwnWorkspace, more: Fill = () => undefined): Fill => (client, keys) => {
  client.setQueryData(keys.own, [seat])
  client.setQueryData(keys.one('w-1'), aCommittee())
  client.setQueryData(keys.roster('w-1'), { items: [], others_with_access: 1 })
  more(client, keys)
}

beforeEach(() => {
  stubMemoryStorage()
  signIn('Committee member')
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('removing someone', () => {
  it('tells a chair to end the open vote first, and an administrator what happens to it', () => {
    expect(removalConsequence(false)).toContain('close that vote first')
    expect(removalConsequence(false)).not.toContain('stop counting')
    expect(removalConsequence(true)).toContain('stop counting')
  })
})

describe('the committees page', () => {
  it('lists someone’s own committees and marks the one in use', () => {
    const page = render('/committees', (client, keys) => client.setQueryData(keys.own, [own(), own({ grant_id: 'g-2', slug: 'schools', name: 'Schools committee' })]))
    expect(page).toContain('href="/w/audit"')
    expect(page).toContain('href="/w/schools"')
    expect(page.match(/In use/g)).toHaveLength(1)
    expect(page).not.toContain('All committees')
  })

  it('shows every committee to those who oversee them, and lets only access administrators add one', () => {
    const fill: Fill = (client, keys) => {
      client.setQueryData(keys.own, [])
      client.setQueryData(keys.list, pageOf(aCommittee()))
    }
    signIn('System Admin')
    expect(render('/committees', fill)).toContain('href="/committees/w-1"')
    expect(render('/committees', fill)).toContain('Set up a committee')
    signIn('Leadership coordinator')
    expect(render('/committees', fill)).toContain('All committees')
    expect(render('/committees', fill)).not.toContain('Set up a committee')
  })

  it('shows a guest what was pinned for them and nothing else', () => {
    signIn('External guest')
    const page = render('/committees', (client, keys) =>
      client.setQueryData(keys.pinned, [{ id: 'p', workspace_name: 'Audit committee', access_mode: 'read', valid_until: null, motion: aMotion(), window: null }]),
    )
    expect(page).toContain('Adopt the plan')
    expect(page).not.toMatch(/Your committees|All committees|School visits/)
  })
})

describe('a committee as its overseers see it', () => {
  it('shows the charter and the members, and never a motion', () => {
    signIn('System Admin')
    const page = render('/committees/w-1', inside(own()))
    expect(page).toContain('Checks the books')
    expect(page).toContain('One other person can open this committee')
    expect(page).toContain('Appoint someone')
    expect(page).not.toMatch(/Motions and votes|Sharing/)
  })

  it('says it is closed to someone it no longer opens for, without the earlier copy', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const keys = workspacesKeys(signedInUser)
    client.setQueryData(keys.one('w-1'), aCommittee())
    await client.fetchQuery({ queryKey: keys.one('w-1'), queryFn: () => Promise.reject(new NotFoundError('Not found.')), staleTime: 0 }).catch(() => undefined)
    const page = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/committees/w-1']}>
          <Routes>
            <Route path="/committees/:workspaceId" element={<CommitteeRecordPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(page).not.toContain('Checks the books')
    expect(page).toContain('no longer open to you')
  })
})

describe('working in a committee', () => {
  it('waits until the tab is under the access of the committee in the address', () => {
    const page = render('/w/audit', inside(own({ grant_id: 'g-7' })))
    expect(page).toContain('Opening the committee')
    expect(page).not.toContain('Checks the books')
  })

  it('tells nobody whether a committee they are not on exists', () => {
    expect(render('/w/secret', inside(own()))).toContain('There is no committee here that you can open')
  })

  it('lets a member vote once, and leaves closing to the chair and secretary', () => {
    const fill: Fill = (client, keys) => client.setQueryData(keys.motions('w-1'), pageOf(aMotion()))
    const member = render('/w/audit/motions', inside(own(), fill))
    expect(member).toContain('Abstain')
    expect(member).not.toContain('Close the vote')
    expect(render('/w/audit/motions', inside(own({ office: 'chair' }), fill))).toContain('Close the vote')
    const voted = render('/w/audit/motions', inside(own(), (client, keys) => client.setQueryData(keys.motions('w-1'), pageOf(aMotion({ own_choice: 'for' })))))
    expect(voted).toContain('You voted “For”')
    expect(voted).not.toContain('Abstain<')
  })

  it('leaves the end of a vote to someone else once a chair stood aside', () => {
    const stoodAside = aMotion({ moved_by_id: 'a-1', recused_ids: ['a-1'] })
    const page = render('/w/audit/motions', inside(own({ office: 'chair' }), (client, keys) => client.setQueryData(keys.motions('w-1'), pageOf(stoodAside))))
    expect(page).toContain('You stood aside from this motion')
    expect(page).not.toMatch(/Close the vote|Withdraw</)
  })

  it('offers an observer nothing to do', () => {
    signIn('Committee observer')
    const page = render('/w/audit/motions', inside(own({ office: 'observer', voting_member: false }), (client, keys) => client.setQueryData(keys.motions('w-1'), pageOf(aMotion()))))
    expect(page).toContain('Adopt the plan')
    expect(page).not.toMatch(/Put a motion forward|Stand aside|Abstain<|Close the vote/)
  })

  it('leaves a closed committee to be read, with nothing to do', () => {
    const page = render('/w/audit/motions', inside(own({ office: 'chair', archived_at: '2026-02-01T00:00:00Z' }), (client, keys) => client.setQueryData(keys.motions('w-1'), pageOf(aMotion()))))
    expect(page).toContain('This committee is closed')
    expect(page).toContain('Adopt the plan')
    expect(page).not.toMatch(/Put a motion forward|Stand aside|Abstain<|Close the vote/)
  })

  it('lets a chair appoint, except to a committee that handles safeguarding', () => {
    const members = (seat: OwnWorkspace) => render('/w/audit/members', inside(seat))
    expect(members(own({ office: 'chair' }))).toContain('Appoint someone')
    expect(members(own({ office: 'chair', is_safeguarding_compartment: true }))).not.toContain('Appoint someone')
  })

  it('keeps motions from a safeguarding focal point, who is cleared to open the committee but sits elsewhere', () => {
    signIn('Safeguarding focal point')
    const page = render('/w/audit', inside(own({ role: 'Safeguarding focal point', office: null, voting_member: false, is_safeguarding_compartment: true })))
    expect(page).toContain('Checks the books')
    expect(page).toContain('>Members<')
    expect(page).not.toContain('>Motions<')
  })

  it('has no sharing and no calendar in a committee that handles safeguarding', () => {
    const page = render('/w/audit', inside(own({ is_safeguarding_compartment: true })))
    expect(page).toContain('Motions')
    expect(page).not.toMatch(/Sharing|School visits/)
  })

  it('lets someone else than the proposer approve, and the other committee accept', () => {
    const show = (seat: OwnWorkspace, link: CollaborationLink) => render('/w/audit/sharing', inside(seat, (client, keys) => client.setQueryData(keys.links, pageOf(link))))
    const chair = own({ office: 'chair' })
    expect(show(chair, aLink())).toContain('>Approve<')
    expect(show(chair, aLink({ proposed_by_id: 'a-1' }))).not.toContain('>Approve<')
    expect(show(own(), aLink())).not.toMatch(/>Approve<|>Stop sharing</)
    const closed = show(chair, aLink({ status: 'expired' }))
    expect(closed).toMatch(/>Ended<.*Audit committee has been archived/)
    expect(closed).not.toContain('>Stop sharing<')
    expect(show(chair, aLink({ status: 'expired', expires_at: '2026-01-01T00:00:00Z' }))).not.toContain('has been archived')
    const incoming = aLink({ source_committee_id: 'w-2', target_committee_id: 'w-1', status: 'source_approved' })
    expect(show(chair, incoming)).toContain('>Accept<')
    expect(show(chair, { ...incoming, status: 'active' })).not.toContain('>Accept<')
    expect(show(chair, { ...incoming, status: 'revoked' })).not.toContain('>Stop sharing<')
  })
})

describe('what is sent', () => {
  it('names the version when closing a vote and a key on every write', async () => {
    const sent = stubServer({
      'POST /workspaces/w-1/motions/m-1/votes': { body: aMotion() },
      'POST /workspaces/w-1/motions/m-1/finalize': { body: aMotion() },
      'GET /coordination/schools?search=Moi': { body: { items: [], has_more: false } },
    })
    const api = createWorkspacesApi('/api/v1')
    await api.vote(aMotion(), 'for', { key: 'k-1' })
    await api.closeMotion(aMotion(), 'decide', { key: 'k-2', version: 2 })
    await api.listSchools(' Moi ')
    expect(sent.map(({ body, ifMatch, key }) => ({ body, ifMatch, key }))).toEqual([
      { body: { choice: 'for' }, ifMatch: null, key: 'k-1' },
      { body: { outcome: 'decide' }, ifMatch: '"2"', key: 'k-2' },
      { body: undefined, ifMatch: null, key: null },
    ])
  })
})
