import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { scholarshipKeys } from '../api/keys'
import type { ApplicationItem, PortalPage } from '../api/types'
import { usePortalScholarships } from '../hooks/usePortalScholarships'
import { graduatesOf } from '../hooks/usePreviewChoice'
import { queryOf } from '../model/filters'
import { aCase, aPortalApplication } from '../testCases'
import { hookOnce } from '../testHooks'
import { PortalApplications } from './PortalApplications'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const row = (graduate_id: string, graduate_name: string): ApplicationItem => ({ ...aCase(), graduate_id, graduate_name, is_assigned_to_me: false })

function loaded(page: Partial<PortalPage>) {
  const client = new QueryClient()
  client.setQueryData(scholarshipKeys.applicationList(queryOf(new URLSearchParams())), {
    pages: [{ items: [row('graduate-2', 'Baraka Test'), row('graduate-1', 'Amani Test'), row('graduate-2', 'Baraka Test')], next_cursor: null }],
    pageParams: [null],
  })
  client.setQueryData(scholarshipKeys.mine(''), {
    pages: [{ items: [], next_cursor: null, graduates: [], open_cycles: [], is_preview: true, ...page }],
    pageParams: [null],
  })
  return client
}
const pageOf = (client: QueryClient) =>
  renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <PortalApplications />
      </MemoryRouter>
    </QueryClientProvider>,
  )

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role: 'Scholarship coordinator', scope: [{ kind: 'ORGANIZATION' }] })
})

afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('previewing the portal against the server', () => {
  it('lists each graduate with an application once, by name', () => {
    expect(graduatesOf([row('b', 'Same Name'), row('a', 'Same Name'), row('c', 'Amani Test'), row('b', 'Same Name')])).toEqual([
      { id: 'c', name: 'Amani Test' },
      { id: 'a', name: 'Same Name' },
      { id: 'b', name: 'Same Name' },
    ])
    expect(hookOnce(() => usePortalScholarships(), loaded({})).graduates.map((graduate) => graduate.name)).toEqual(['Nobody', 'Amani Test', 'Baraka Test'])
  })

  it('asks staff with no page of their own to choose someone', () => {
    const html = pageOf(loaded({}))
    expect(html).toContain('Choose a graduate to preview their page.')
    expect(html).not.toContain('You are previewing this portal')
    expect(html).not.toContain('Start an application')
  })

  it('opens the page of a member of staff who is also a graduate, and lets them write to it', () => {
    const own = loaded({ graduates: [{ id: 'graduate-9', name: 'Amani Test' }], items: [aPortalApplication()], is_preview: false })
    const portal = hookOnce(() => usePortalScholarships(), own)
    expect(portal.access).toEqual({ graduateId: 'graduate-9', isPreview: false })
    expect(portal.isUnlinked).toBe(false)
    expect(pageOf(own)).toContain('PSS-2026-TEST0001')
  })
})
