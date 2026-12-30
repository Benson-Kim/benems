import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DutyScope } from '@/lib/missionTypes'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import type { FxQuote, FxTransfer } from './api/fxTypes'
import { financeKeys } from './api/keys'
import type { FundPool } from './api/types'
import { TreasuryFxConsole } from './components/TreasuryFxConsole'
import { aQuote, aTransfer } from './testFx'
import { ME, OTHER } from './testLedger'
import { aPool } from './testRecords'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const signIn = (role: string, scope: DutyScope[] = [{ kind: 'ORGANIZATION' }]) =>
  signInSession({ memberId: 'm-1', accountId: ME.id, name: ME.name, initials: 'AE', role, scope, activeGrantId: 'g-1' })

const pageOf = <T,>(items: T[]) => ({ pages: [{ items, next_cursor: null }], pageParams: [null] })
const both = [aPool(), aPool({ id: 'usd', code: 'DOLLARS', name: 'Dollar fund', currency: 'USD', balance_minor: 500_000 })]

function render({ pools = both, transfers = [], quotes = [] }: { pools?: FundPool[]; transfers?: FxTransfer[]; quotes?: FxQuote[] } = {}) {
  const client = new QueryClient()
  const keys = financeKeys(signedInUser.sessionEpoch)
  client.setQueryData(keys.poolList(false), pageOf(pools))
  client.setQueryData(keys.transfers, pageOf(transfers))
  client.setQueryData(keys.rates, pageOf(quotes))
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <TreasuryFxConsole />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}
const offers = (html: string, label: string) => new RegExp(`<button[^>]*>${label}`).test(html)

beforeEach(() => {
  stubMemoryStorage()
  signIn('Leadership coordinator')
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('the treasury console', () => {
  it('shows what each pool holds in its own currency', () => {
    const html = render()
    expect(html).toContain('KES 10,000.00')
    expect(html).toContain('USD 5,000.00')
    expect(offers(html, 'Exchange')).toBe(true)
  })

  it('offers no exchange while every pool holds one currency', () => {
    expect(offers(render({ pools: [aPool()] }), 'Exchange')).toBe(false)
  })

  it('tells everyone else why they cannot open it', () => {
    signIn('Finance officer')
    const html = render()
    expect(html).toContain('role="alert"')
    expect(html).not.toContain('Dollar fund')
  })

  it('offers approval and settling to somebody other than whoever started it', () => {
    expect(offers(render({ transfers: [aTransfer()] }), 'Approve')).toBe(true)
    expect(offers(render({ transfers: [aTransfer({ status: 'APPROVED' })] }), 'Settle')).toBe(true)
    for (const status of ['INITIATED', 'APPROVED'] as const) {
      const own = render({ transfers: [aTransfer({ status, initiated_by: ME })] })
      expect(offers(own, 'Approve') || offers(own, 'Settle')).toBe(false)
      expect(offers(own, 'Cancel')).toBe(true)
    }
  })

  it('offers approval of a rate to somebody other than whoever recorded it', () => {
    const waiting = { is_in_use: false, approved_by: null, approved_at: null }
    expect(offers(render({ quotes: [aQuote({ ...waiting, recorded_by: OTHER })] }), 'Approve')).toBe(true)
    expect(offers(render({ quotes: [aQuote({ ...waiting, recorded_by: ME })] }), 'Approve')).toBe(false)
    expect(offers(render({ quotes: [aQuote()] }), 'Approve')).toBe(false)
  })

  it('shows the rate and the fees of a wire beside what leaves and arrives', () => {
    const html = render({ transfers: [aTransfer()] })
    expect(html).toContain('1 USD = 129.50 KES')
    expect(html).toContain('sending bank USD 25.00')
  })
})
