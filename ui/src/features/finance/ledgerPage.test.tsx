import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DutyScope } from '@/lib/missionTypes'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { financeKeys } from './api/keys'
import { ChartOfAccounts } from './components/ChartOfAccounts'
import { FiscalPeriods } from './components/FiscalPeriods'
import { JournalEntries } from './components/JournalEntries'
import { JournalVouchers } from './components/JournalVouchers'
import { LedgerWorkbench } from './components/LedgerWorkbench'
import { TrialBalanceSheet } from './components/TrialBalanceSheet'
import { ME, OTHER, anAccount, anEntry, aPeriod, aVoucher } from './testLedger'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))
vi.mock('@/lib/dates', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/dates')>()), orgTodayIso: () => '2026-03-10' }))

type Keys = ReturnType<typeof financeKeys>

const signIn = (role: string, scope: DutyScope[] = [{ kind: 'ORGANIZATION' }]) =>
  signInSession({ memberId: 'm-1', accountId: ME.id, name: ME.name, initials: 'AE', role, scope, activeGrantId: 'g-1' })

function render(page: React.ReactElement, fill: (client: QueryClient, keys: Keys) => void = () => undefined) {
  const client = new QueryClient()
  fill(client, financeKeys(signedInUser.sessionEpoch))
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>{page}</MemoryRouter>
    </QueryClientProvider>,
  )
}

const pageOf = <T,>(...items: T[]) => ({ pages: [{ items, next_cursor: null }], pageParams: [null] })
const year = (...periods: ReturnType<typeof aPeriod>[]) => ({ items: [{ id: 'y-1', version: 1, name: 'Year 2026', starts_on: '2026-01-01', ends_on: '2026-12-31', periods }] })
const offers = (html: string, label: string) => new RegExp(`<button[^>]*>(?:<svg.*?</svg>)?${label}`).test(html)

beforeEach(() => {
  stubMemoryStorage()
  signIn('Finance officer')
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('the general ledger page', () => {
  it('has a tab for each part of the ledger', () => {
    const html = render(<LedgerWorkbench />)
    for (const label of ['Entries', 'Vouchers', 'Trial balance', 'Accounts', 'Fiscal periods']) expect(html).toContain(label)
  })

  it('tells finance staff of one committee why they cannot open it', () => {
    signIn('Finance officer', [])
    const html = render(<LedgerWorkbench />)
    expect(html).toContain('role="alert"')
    expect(html).not.toContain('role="tab"')
  })
})

describe('what each person is offered', () => {
  const entries = (client: QueryClient, keys: Keys) => client.setQueryData(keys.entries, pageOf(anEntry()))

  it('offers undoing an entry to those who prepare, unless the server refuses it', () => {
    expect(offers(render(<JournalEntries />, entries), 'Undo')).toBe(true)
    const kept = render(<JournalEntries />, (client, keys) =>
      client.setQueryData(keys.entries, pageOf(anEntry({ reversal_target: null, reversal_refusal: 'It is undone already.', reversed_by_batch_id: 'e-2' }))),
    )
    expect(offers(kept, 'Undo')).toBe(false)
    expect(kept).toContain('Undone by a later entry')
    signIn('Finance approver')
    expect(offers(render(<JournalEntries />, entries), 'Undo')).toBe(false)
  })

  it('offers approval of a voucher to an approver who did not prepare it', () => {
    const vouchers = (preparer: typeof ME) => (client: QueryClient, keys: Keys) =>
      client.setQueryData(keys.vouchers, pageOf(aVoucher({ status: 'PENDING_APPROVAL', prepared_by: preparer })))
    expect(offers(render(<JournalVouchers />, vouchers(OTHER)), 'Approve')).toBe(false)
    signIn('Finance approver')
    expect(offers(render(<JournalVouchers />, vouchers(OTHER)), 'Approve')).toBe(true)
    expect(offers(render(<JournalVouchers />, vouchers(ME)), 'Approve')).toBe(false)
    expect(render(<JournalVouchers />, vouchers(ME))).toContain('someone else approves')
  })

  it('offers closing periods and adding accounts to those who prepare only', () => {
    const books = (client: QueryClient, keys: Keys) => {
      client.setQueryData(keys.fiscalYears, year(aPeriod()))
      client.setQueryData(keys.accounts, { items: [anAccount()] })
    }
    expect(offers(render(<FiscalPeriods />, books), 'Close to daily entries')).toBe(true)
    expect(offers(render(<ChartOfAccounts />, books), 'Rename')).toBe(true)
    signIn('US board liaison')
    expect(offers(render(<FiscalPeriods />, books), 'Close to daily entries')).toBe(false)
    expect(offers(render(<ChartOfAccounts />, books), 'Rename')).toBe(false)
  })
})

it('says that no money can be recorded before there is a fiscal year', () => {
  expect(render(<FiscalPeriods />, (client, keys) => client.setQueryData(keys.fiscalYears, { items: [] }))).toContain('no money can be recorded')
})

it('shows what each account holds on its own side, and that the books agree', () => {
  const row = { ...anEntry().lines[1], account_type: 'LIABILITY', normal_balance: 'CREDIT' }
  const html = render(<TrialBalanceSheet />, (client, keys) =>
    client.setQueryData(keys.trialBalance('2026-03-10'), { as_of: '2026-03-10', functional_currency: 'KES', rows: [row], functional_debit_minor: 90_000, functional_credit_minor: 90_000, has_sealed_entries: true }),
  )
  expect(html).toContain('Debits KES 900.00, credits KES 900.00')
  expect(html).not.toContain('-KES')
  expect(html).toContain('sealed for safeguarding')
})
