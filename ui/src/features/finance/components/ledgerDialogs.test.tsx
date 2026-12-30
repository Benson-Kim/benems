import { Children, isValidElement, type ReactElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Button } from '@/components/ui/Button'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { financeKeys } from '../api/keys'
import { ledgerApi } from '../api/ledgerApi'
import { useAccountMutations, usePeriodMutations, useVoucherMutations } from '../hooks/useLedger'
import { hookOnce, settled } from '../testHooks'
import { ME, anAccount, anEntry, aPeriod, aVoucher } from '../testLedger'
import { AccountForm } from './ChartOfAccounts'
import { ReopenForm, YearForm } from './FiscalPeriods'
import { ReversalDialog } from './ReversalDialog'
import { VoucherForm } from './VoucherForm'

const effects = vi.hoisted(() => ({ run: false }))

// The page itself is not drawn here, so nothing else would run them.
vi.mock('react', async (importOriginal) => {
  const react = await importOriginal<typeof import('react')>()
  return { ...react, useEffect: (effect: () => void, needs?: readonly unknown[]) => (effects.run ? effect() : react.useEffect(effect, needs)) }
})
// The real one draws into the page's body.
vi.mock('@/components/ui/SidePanel', () => ({ SidePanel: ({ title, children }: { title: string; children: ReactNode }) => <section aria-label={title}>{children}</section> }))

type Props = Record<string, unknown> & { children?: ReactNode; footer?: ReactNode }

const buttonsIn = (node: ReactNode): ReactElement<Props>[] =>
  Children.toArray(node).flatMap((child) =>
    isValidElement<Props>(child) ? [...(child.type === Button ? [child] : []), ...buttonsIn(child.props.children), ...buttonsIn(child.props.footer)] : [],
  )

const signIn = (hasSafeguardingGrant = false) =>
  signInSession({ memberId: 'm-1', accountId: ME.id, name: ME.name, initials: 'AE', role: 'Finance officer', scope: [{ kind: 'ORGANIZATION' }], activeGrantId: 'g-1', hasSafeguardingGrant })

const client = () => {
  const filled = new QueryClient()
  const keys = financeKeys(signedInUser.sessionEpoch)
  filled.setQueryData(keys.accounts, { items: [anAccount()] })
  filled.setQueryData(keys.fiscalYears, { items: [{ id: 'y-1', version: 1, name: 'Year 2026', starts_on: '2026-01-01', ends_on: '2026-12-31', periods: [aPeriod()] }] })
  filled.setQueryData(keys.entry('e-1'), anEntry())
  return filled
}

beforeEach(() => {
  stubMemoryStorage()
  signIn()
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const nothing = () => undefined
const NewVoucher = () => <VoucherForm voucher={null} mutations={useVoucherMutations()} onClose={nothing} onSaved={nothing} />
const NewYear = () => <YearForm mutations={usePeriodMutations()} onClose={nothing} onSaved={nothing} />
const NewReopening = () => <ReopenForm period={aPeriod()} mutations={usePeriodMutations()} onClose={nothing} onSaved={nothing} />
const NewAccount = () => <AccountForm account={null} mutations={useAccountMutations()} onClose={nothing} onSaved={nothing} />

describe('forms of the general ledger', () => {
  const drawn = (form: ReactNode) => renderToStaticMarkup(<QueryClientProvider client={client()}>{form}</QueryClientProvider>)

  it.each([
    ['voucher', <NewVoucher />],
    ['fiscal year', <NewYear />],
    ['reopening', <NewReopening />],
    ['account', <NewAccount />],
  ])('ask for no names of students or graduates: %s', (_, form) => {
    expect(drawn(form)).toContain('Never name a student or graduate.')
  })

  it('offer the seal on a voucher to people who are cleared only, and say when to set it', () => {
    expect(drawn(<NewVoucher />)).not.toContain('type="checkbox"')
    signIn(true)
    expect(drawn(<NewVoucher />)).toContain('type="checkbox"')
    expect(drawn(<NewVoucher />)).toContain('before you save it the first time')
  })
})

describe('approving that an entry is undone', () => {
  function dialog(error: string | null = null) {
    const form = { busy: false, error, isOutdated: false, refuse: vi.fn(), clear: vi.fn(), modal: null }
    const mutations = { form, approve: vi.fn(), askToReverse: vi.fn() }
    const onSaved = vi.fn()
    const voucher = aVoucher({ status: 'PENDING_APPROVAL', reverses_batch_id: 'e-1' })
    effects.run = true
    try {
      const tree = hookOnce(() => ReversalDialog({ entryId: 'e-1', voucher, mutations: mutations as never, onClose: vi.fn(), onSaved }), client())
      const [, confirm] = buttonsIn(tree).map((button) => button.props as { disabled?: boolean; onClick: () => void })
      return { confirm, voucher, onSaved, ...mutations }
    } finally {
      effects.run = false
    }
  }

  it('sends the period and the day that were shown', () => {
    vi.spyOn(ledgerApi, 'getEntry').mockReturnValue(new Promise(() => undefined))
    const { confirm, approve, voucher, onSaved } = dialog()
    confirm.onClick()
    expect(approve).toHaveBeenCalledExactlyOnceWith(voucher, onSaved, { fiscal_period_id: 'p-4', accounting_date: '2026-04-01' })
  })

  it('reads the entry again once the server refuses, because its period may have changed', async () => {
    const read = vi.spyOn(ledgerApi, 'getEntry').mockResolvedValue(anEntry())
    dialog()
    await settled()
    const before = read.mock.calls.length
    dialog('The period was closed meanwhile.')
    await settled()
    expect(read.mock.calls.length).toBeGreaterThan(before)
    expect(read).toHaveBeenLastCalledWith('e-1', expect.anything())
  })
})
