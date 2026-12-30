import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DutyScope } from '@/lib/missionTypes'
import type { ScopeKind } from '@/lib/scopeKinds'
import { signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { EventBudget, FundPoolLedger, MissionAllocations } from './index'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const EVENT = '66666666-7777-4888-8999-aaaaaaaaaaaa'
const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const signIn = (role: string, scope = org) => signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role, scope })

const render = (page: React.ReactNode) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>{page}</MemoryRouter>
    </QueryClientProvider>,
  )

beforeEach(() => {
  stubMemoryStorage()
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('against the server', () => {
  it('asks nothing about an event the server does not keep, and shows none of the browser’s own money', () => {
    signIn('System Admin')
    const pages = render(<EventBudget eventId="MT-2027" readOnly={false} />) + render(<MissionAllocations eventId="MT-2027" readOnly={false} />)
    expect(pages).toContain('once this event is kept on the server')
    expect(pages + render(<FundPoolLedger />)).not.toMatch(/Lodging deposit|Second-year fees|General fund/)
  })

  it('offers changes only to those who may make them', () => {
    signIn('Mission coordinator', [{ kind: 'EVENT', eventId: EVENT }])
    expect(render(<EventBudget eventId={EVENT} readOnly={false} />)).toContain('Payment or income')
    expect(render(<EventBudget eventId={EVENT} readOnly />)).not.toContain('Payment or income')
    expect(render(<FundPoolLedger />)).toContain('can see fund pools')
    signIn('Leadership coordinator')
    expect(render(<FundPoolLedger />)).toContain('skeleton')
  })

  it('keeps the money of a whole event from someone who works on one part of its retreat', () => {
    const scope: DutyScope[] = [{ kind: 'EVENT', eventId: EVENT }]
    const budgetUnder = (scopeType: ScopeKind) => {
      const access = { id: 'g-1', role: 'Retreat coordinator', scopeType, scopeId: 'part-1', scope, scopeRef: 'Part', parentEventRef: 'August retreat', includeDescendants: false }
      const grants = [{ ...access, hasSafeguardingGrant: false, expiresAt: null }]
      signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role: access.role, scope, activeGrantId: 'g-1', grants })
      return render(<EventBudget eventId={EVENT} readOnly={false} />)
    }
    expect(budgetUnder('EVENT')).not.toContain('can see an event')
    expect(budgetUnder('RETREAT_DAY')).toContain('can see an event')
    expect(budgetUnder('RETREAT_SESSION')).toContain('can see an event')
  })

  it('tells anyone else who can see the money', () => {
    signIn('Content editor')
    expect(render(<EventBudget eventId={EVENT} readOnly={false} />)).toContain('can see an event')
    expect(render(<MissionAllocations eventId={EVENT} readOnly={false} />)).not.toContain('Loading')
  })
})
