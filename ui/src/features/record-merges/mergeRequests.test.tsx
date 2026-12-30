import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { scopedQueryKey } from '@/lib/scopedQueryKey'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { MergeRequestsPage } from './index'
import { createMergesApi, MERGE_STATUSES, type MergeRequest } from './mergesApi'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

interface Contract {
  paths: Record<string, unknown>
  components: { schemas: Record<string, { properties: Record<string, unknown>; enum?: string[] }> }
}
const documents = import.meta.glob<string>('../../../../api/openapi/benems.openapi.json', { query: '?raw', import: 'default', eager: true })
const contract = JSON.parse(Object.values(documents)[0]) as Contract

const party = (change = {}) => ({ id: 'b-1', kh_code: 'BEN-1', full_name: 'Baraka Example', version: 1, has_account: false, ...change })
const aMerge = (change: Partial<MergeRequest> = {}): MergeRequest => ({
  id: 'm-1',
  status: 'pending',
  source: party(),
  target: party({ id: 'b-2', kh_code: 'BEN-2' }),
  source_version: 1,
  target_version: 1,
  is_stale: false,
  reason: 'Same index number',
  requested_by_id: 'a-2',
  requested_by_name: 'Neema Asker',
  decided_by_id: null,
  decision_note: '',
  created_at: '2026-12-01T09:00:00Z',
  decided_at: null,
  ...change,
})

function page(role: string, ...items: MergeRequest[]) {
  signInSession({ memberId: 'm-1', accountId: 'a-1', name: 'Amani Test', initials: 'AT', role, scope: [{ kind: 'ORGANIZATION' }], activeGrantId: 'g-1' })
  const client = new QueryClient()
  client.setQueryData(scopedQueryKey(signedInUser, 'merge-requests', 'list', 'pending'), { pages: [{ items, next_cursor: null }], pageParams: [null] })
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <MergeRequestsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}
const MERGE = 'aria-label="Merge BEN-1 into BEN-2"'
const REFUSE = 'aria-label="Refuse BEN-1 into BEN-2"'

beforeEach(stubMemoryStorage)
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('merge requests that wait', () => {
  it.each(['System Admin', 'Leadership coordinator', 'Records steward'])('are decided by a %s', (role) => {
    const html = page(role, aMerge())
    expect(html).toContain('Neema Asker, 01 Dec 2026')
    expect(html).toContain('Same index number')
    expect(html).toContain(MERGE)
    expect(html).toContain(REFUSE)
  })

  it('are only read by somebody who may ask but not decide', () => {
    const html = page('Scholarship coordinator', aMerge())
    expect(html).toContain('Baraka Example (BEN-1)')
    expect(html).not.toContain(MERGE)
    expect(html).not.toContain(REFUSE)
  })

  it('are not decided by the person who asked', () => {
    const html = page('Records steward', aMerge({ requested_by_id: 'a-1' }))
    expect(html).toContain('You asked for this, so somebody else decides.')
    expect(html).not.toContain(MERGE)
    expect(html).not.toContain(REFUSE)
  })

  it('can only be refused once a record changed', () => {
    const html = page('Records steward', aMerge({ is_stale: true }))
    expect(html).toContain('can no longer be approved')
    expect(html).not.toContain(MERGE)
    expect(html).toContain(REFUSE)
  })

  it('leave no empty page', () => {
    expect(page('Records steward')).toContain('No merge is waiting for a decision.')
  })
})

it('keeps what was decided, and offers nothing more', () => {
  const html = page('Records steward', aMerge({ status: 'rejected', decided_at: '2026-12-02T09:00:00Z', decision_note: 'Two sisters' }))
  expect(html).toContain('Two sisters')
  expect(html).not.toContain(REFUSE)
})

describe('what is asked of the server', () => {
  it('is what the contract promises', () => {
    const { schemas } = contract.components
    expect(Object.keys(aMerge()).sort()).toEqual(Object.keys(schemas.MergeRequestResponse.properties).sort())
    expect(Object.keys(party()).sort()).toEqual(Object.keys(schemas.MergeParty.properties).sort())
    expect(schemas.MergeRequestStatus.enum).toEqual([...MERGE_STATUSES])
  })

  it('goes to the routes for a list, an approval and a refusal', async () => {
    const asked = vi.fn((url: string, init: RequestInit) => Promise.resolve(new Response(JSON.stringify({ items: [], next_cursor: null, sent: [url, init.method] }), { status: 200, headers: { 'Content-Type': 'application/json' } })))
    vi.stubGlobal('fetch', asked)
    vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
    const api = createMergesApi('https://app.test/api/v1')
    await api.listMerges('pending', null)
    await api.approve('m-1', { key: 'k-1' })
    await api.reject('m-1', 'Two sisters', { key: 'k-2' })
    const calls = asked.mock.calls.filter(([url]) => url.includes('merge-requests'))
    expect(calls.map(([url]) => url.replace('https://app.test/api/v1', ''))).toEqual([
      '/beneficiary-merge-requests?status=pending&limit=25',
      '/beneficiary-merge-requests/m-1/approve',
      '/beneficiary-merge-requests/m-1/reject',
    ])
    expect(calls.slice(1).map(([, init]) => init.body)).toEqual(['{"note":""}', '{"note":"Two sisters"}'])
    for (const step of ['approve', 'reject']) expect(contract.paths).toHaveProperty([`/api/v1/beneficiary-merge-requests/{request_id}/${step}`, 'post'])
  })
})
