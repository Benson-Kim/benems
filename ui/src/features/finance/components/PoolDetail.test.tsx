import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { financeKeys } from '../api/keys'
import type { PoolMovement, PoolRefund } from '../api/types'
import { amani, aPayment, aPool, aRefund, baraka, chebet } from '../testRecords'
import { PoolDetail } from './PoolDetail'

const signIn = ({ id, name }: typeof amani, role = 'Leadership coordinator') =>
  signInSession({ memberId: 'm-1', accountId: id, name, initials: 'T', role, scope: [{ kind: 'ORGANIZATION' }], activeGrantId: 'g-1' })

const pageOf = <T,>(items: T[]) => ({ pages: [{ items, next_cursor: null }], pageParams: [null] })

function draw({ refunds = [], moved = [], archived = false }: { refunds?: PoolRefund[]; moved?: PoolMovement[]; archived?: boolean }) {
  const client = new QueryClient()
  const keys = financeKeys(signedInUser.sessionEpoch)
  client.setQueryData(keys.withdrawals('pool-1'), pageOf([]))
  client.setQueryData(keys.refunds('pool-1'), pageOf(refunds))
  client.setQueryData(keys.movements('pool-1'), pageOf(moved))
  const pool = aPool(archived ? { archived_at: '2026-12-01T09:00:00Z' } : {})
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <PoolDetail pool={pool} />
    </QueryClientProvider>,
  )
  const offered = ['Confirm', 'Turn down', 'Record refund'].filter((label) => new RegExp(`<button[^>]*>${label}<`).test(html))
  return { html, offered }
}

beforeEach(() => {
  stubMemoryStorage()
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('refunds on the page of a pool', () => {
  it('asks somebody other than the recorder to confirm', () => {
    signIn(amani)
    const own = draw({ refunds: [aRefund()] })
    expect(own.offered).toEqual(['Turn down'])
    expect(own.html).toContain('someone else confirms it')
    signIn(baraka)
    expect(draw({ refunds: [aRefund()] }).offered).toEqual(['Confirm', 'Turn down'])
  })

  it('offers nothing on one that was decided', () => {
    signIn(chebet)
    const confirmed = aRefund({ status: 'CONFIRMED', confirmed_by: baraka, confirmed_at: '2026-11-06T09:00:00Z' })
    const { html, offered } = draw({ refunds: [confirmed] })
    expect(offered).toEqual([])
    expect(html).toContain('Back in the pool')
  })

  it('are recorded from a payment that has something left, in a pool that is open', () => {
    signIn(amani)
    expect(draw({ moved: [aPayment()] }).offered).toEqual(['Record refund'])
    expect(draw({ moved: [aPayment({ refundable_minor: 0 })] }).offered).toEqual([])
    expect(draw({ moved: [aPayment()], archived: true }).offered).toEqual([])
  })
})
