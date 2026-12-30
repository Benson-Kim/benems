import { Children, isValidElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Modal } from '@/components/ui/Modal'
import { authApi } from '@/lib/authApi'
import { UserFacingError } from '@/lib/errors'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { DeliberatePress } from '@/lib/useDeliberatePress'
import { fxApi } from '../api/fxApi'
import type { FxLot, FxQuote } from '../api/fxTypes'
import { financeKeys } from '../api/keys'
import { useQuoteMutations, useTransferMutations } from '../hooks/useFx'
import { hookOnce, settled } from '../testHooks'
import { aLot, aQuote, aTransfer } from '../testFx'
import { ME } from '../testLedger'
import { aPool } from '../testRecords'
import { FxLotDrawer } from './FxLotDrawer'
import { FxQuoteForm } from './FxQuoteForm'
import { FxWireDialog } from './FxWireDialog'

const typed = vi.hoisted(() => ({ first: [] as unknown[] }))

// The first render shows what somebody has typed or chosen, since nothing can be typed into static markup.
vi.mock('react', async (importOriginal) => {
  const react = await importOriginal<typeof import('react')>()
  return { ...react, useState: (start: unknown) => react.useState(typed.first.length > 0 ? typed.first.shift() : start) }
})
// The real ones draw into the page's body.
type Shell = { title: string; subtitle?: string; children: ReactNode; footer?: ReactNode }
vi.mock('@/components/ui/SidePanel', () => ({ SidePanel: ({ title, children }: Shell) => <section aria-label={title}>{children}</section> }))
vi.mock('@/components/ui/Modal', () => ({
  Modal: ({ title, children, footer }: Shell) => (
    <section aria-label={title}>
      {children}
      {footer}
    </section>
  ),
}))

const pool = aPool()
const dollars = aPool({ id: 'usd', code: 'DOLLARS', name: 'Dollar fund', currency: 'USD', balance_minor: 500_000 })
const nothing = () => undefined
const keys = () => financeKeys(signedInUser.sessionEpoch)
const pageOf = <T,>(items: T[], next: string | null = null) => ({ pages: [{ items, next_cursor: next }], pageParams: [null] })

const drawn = (node: ReactNode, client: QueryClient) => renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>)
const textOf = (html: string) => html.replace(/<[^>]+>/g, '').replace(/&#x27;/g, "'")

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ memberId: 'm-1', accountId: ME.id, name: ME.name, initials: 'AE', role: 'Leadership coordinator', scope: [{ kind: 'ORGANIZATION' }], activeGrantId: 'g-1' })
  authApi.clearStepUp()
})
afterEach(() => {
  typed.first = []
  signOutSession()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('what the money in a pool cost', () => {
  function drawer(amount: string, lots: FxLot[] | null, next: string | null = null) {
    const client = new QueryClient()
    if (lots) client.setQueryData(keys().lots(pool.id), pageOf(lots, next))
    typed.first = [amount]
    return textOf(drawn(<FxLotDrawer pool={pool} onClose={nothing} />, client))
  }

  it('is worked out for a payment from the money that was read', () => {
    expect(drawer('647.50', [aLot()])).toContain('It would cost USD 5.00, worth KES 647.50.')
    expect(drawer('1,295.01', [aLot()])).toContain('does not hold enough')
    expect(drawer('1,295.01', [aLot()], 'more')).toContain('Show more below')
  })

  it('never calls a pool short while its cost is unknown or was not read', () => {
    const untraced = drawer('10', [])
    expect(untraced).toContain('is known once money next moves in this pool')
    expect(untraced).toContain('held money before its cost was kept')
    for (const text of [untraced, drawer('10', null)]) expect(text).not.toContain('does not hold enough')
  })
})

describe('recording a rate', () => {
  const Form = () => <FxQuoteForm mutations={useQuoteMutations()} onClose={nothing} onSaved={nothing} />

  it('asks for no names of students or graduates', () => {
    expect(drawn(<Form />, new QueryClient())).toContain('Never name a student or graduate.')
  })

  it('hands back the rate, so the page can say whether it waits', async () => {
    const saved = aQuote({ approved_by: null })
    vi.spyOn(fxApi, 'recordQuote').mockResolvedValue(saved)
    vi.spyOn(authApi, 'hasRecentStepUp').mockReturnValue(true)
    const onSaved = vi.fn()
    const input = { base_currency: 'USD', quote_currency: 'KES', rate_scaled: 1, effective_date: '2026-03-10', quote_source: 'Central bank' } as const
    hookOnce(useQuoteMutations).record(input, onSaved)
    await settled()
    expect(onSaved).toHaveBeenCalledExactlyOnceWith(saved)
  })
})

describe('starting a wire', () => {
  const values = { sourceId: 'usd', destId: pool.id, amount: '1,000.00', wireFee: '25', intermediaryFee: '', receivingFee: '500', reference: '' }
  const Dialog = ({ step }: { step: number }) => {
    const mutations = useTransferMutations()
    typed.first = [step, values]
    return <FxWireDialog pools={[pool, dollars]} sourceId="usd" mutations={mutations} onClose={nothing} onSaved={nothing} />
  }
  function at(step: number) {
    const client = new QueryClient()
    client.setQueryData(keys().latestRate('USD', 'KES'), aQuote())
    return drawn(<Dialog step={step} />, client)
  }
  /** The dialog once the rates were read, or could not be. */
  function read(step: number, rate: FxQuote | Error) {
    const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
    const query = client.getQueryCache().build(client, { queryKey: keys().latestRate('USD', 'KES') })
    query.setState(rate instanceof Error ? { status: 'error', error: rate } : { status: 'success', data: rate, dataUpdatedAt: Date.now() + 60_000 })
    return drawn(<Dialog step={step} />, client)
  }

  it('says which step it is, also to a screen reader', () => {
    expect(at(0)).toMatch(/role="status"[^>]*>Step 1 of 3: Pools/)
    expect(at(1)).toMatch(/role="status"[^>]*>Step 2 of 3: Amount and fees/)
  })

  it('asks for no names of students or graduates', () => {
    expect(at(1)).toContain('Never name a student or graduate.')
  })

  it('never says that there is no rate when the rates could not be read', () => {
    const html = read(1, new Error('The server did not answer.'))
    expect(html).toContain('The server did not answer.')
    expect(html).toContain('Try again')
    expect(html).not.toContain('rate is in use')
    expect(html).toMatch(/<button[^>]* disabled=""[^>]*>Next/)
  })

  it('names the accounts as the ledger does', () => {
    const text = textOf(read(2, aQuote()))
    for (const name of ['1010-USD Bank account in US dollars', '5810 Bank and wire transfer fees', '1095-KES Currency exchange position in Kenya shillings']) expect(text).toContain(name)
    expect(text).toContain('gain or loss on exchange')
  })

  it.each([
    [1, false],
    [2, true],
  ])('leaves out a press that comes too soon at step %i, and waits for a rest where it sends', (step, isFinal) => {
    const accepts = vi.spyOn(DeliberatePress.prototype, 'accepts').mockReturnValueOnce(false).mockReturnValueOnce(true)
    const mutations = hookOnce(useTransferMutations)
    const tree = hookOnce(() => {
      typed.first = [step, values]
      return FxWireDialog({ pools: [pool, dollars], sourceId: 'usd', mutations, onClose: nothing, onSaved: nothing })
    })
    if (!isValidElement<Shell>(tree) || tree.type !== Modal || !isValidElement<{ children: ReactNode }>(tree.props.footer)) throw new Error('No dialog')
    const onward = Children.toArray(tree.props.footer.props.children)[1]
    if (!isValidElement<{ onClick: (e: unknown) => void }>(onward)) throw new Error('No button')
    const preventDefault = vi.fn()
    onward.props.onClick({ timeStamp: 1200, preventDefault })
    expect(preventDefault).toHaveBeenCalledOnce()
    onward.props.onClick({ timeStamp: 3000, preventDefault })
    expect(preventDefault).toHaveBeenCalledOnce()
    expect(accepts.mock.calls).toEqual([
      [1200, { isFinal }],
      [3000, { isFinal }],
    ])
  })

  it('shows and sends nothing worked out with a rate that is being read again', () => {
    const html = at(2)
    expect(html).toContain('Loading the exchange rate')
    expect(html).not.toContain('Arrives in')
    expect(html).toMatch(/<button[^>]* disabled=""[^>]*>Send for approval/)
  })
})

describe('a refusal because of the rate', () => {
  it.each(['exchange_rate_replaced', 'exchange_rate_expired', 'exchange_rate_corrected'])('reads the lists and the rate again: %s', async (code) => {
    const client = new QueryClient()
    const reload = vi.spyOn(client, 'invalidateQueries').mockResolvedValue(undefined)
    vi.spyOn(authApi, 'hasRecentStepUp').mockReturnValue(true)
    vi.spyOn(fxApi, 'moveTransfer').mockRejectedValue(new UserFacingError('The rate moved on.', { code }))
    hookOnce(useTransferMutations, client).move(aTransfer(), 'approve')
    await settled()
    await settled()
    expect(reload).toHaveBeenCalledWith({ queryKey: keys().pools })
    expect(keys().latestRate('USD', 'KES').slice(0, keys().pools.length)).toEqual(keys().pools)
  })
})
