import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { stubMemoryStorage } from '@/lib/testStorage'
import { createLedgerApi } from './ledgerApi'

const BASE = 'https://app.test/api/v1'
const ID = '11111111-2222-4333-8444-555555555555'
const api = createLedgerApi(BASE)

function stubFetch(body: unknown = {}) {
  const calls: { url: string; init: RequestInit }[] = []
  vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    calls.push({ url: String(url).replace(BASE, ''), init: init ?? {} })
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  return calls
}

beforeEach(() => {
  stubMemoryStorage()
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const write = { key: 'intent-1' }
const change = { key: 'intent-1', version: 3 }
const voucher = { description: 'Fees', fiscal_period_id: 'p', accounting_date: '2026-03-31', lines: [] }

describe('writes to the ledger', () => {
  const cases: [string, () => Promise<unknown>, string, unknown, boolean][] = [
    ['updateAccount', () => api.updateAccount(ID, { name: 'B' }, change), `PATCH /finance/accounts/${ID}`, { name: 'B' }, true],
    ['createYear', () => api.createYear({ name: '2027', starts_on: '2027-01-01' }, write), 'POST /finance/fiscal-years', { name: '2027', starts_on: '2027-01-01' }, false],
    ['movePeriod', () => api.movePeriod(ID, 'approve-hard-close', change), `POST /finance/fiscal-periods/${ID}/approve-hard-close`, {}, true],
    ['askToReopen', () => api.askToReopen(ID, { reason: 'Late', hours: 48 }, write), `POST /finance/fiscal-periods/${ID}/reopen-requests`, { reason: 'Late', hours: 48 }, false],
    ['approveReopening', () => api.approveReopening(ID, change), `POST /finance/period-reopens/${ID}/approve`, {}, true],
    ['createVoucher', () => api.createVoucher(voucher, write), 'POST /finance/journal-vouchers', voucher, false],
    ['updateVoucher', () => api.updateVoucher(ID, voucher, change), `PATCH /finance/journal-vouchers/${ID}`, voucher, true],
    ['submitVoucher', () => api.submitVoucher(ID, change), `POST /finance/journal-vouchers/${ID}/submit`, {}, true],
    ['approveVoucher', () => api.approveVoucher(ID, null, change), `POST /finance/journal-vouchers/${ID}/approve`, {}, true],
    [
      'approveVoucher of a reversal',
      () => api.approveVoucher(ID, { fiscal_period_id: ID, accounting_date: '2026-04-01' }, change),
      `POST /finance/journal-vouchers/${ID}/approve`,
      { fiscal_period_id: ID, accounting_date: '2026-04-01' },
      true,
    ],
    ['cancelVoucher', () => api.cancelVoucher(ID, 'Twice', change), `POST /finance/journal-vouchers/${ID}/cancel`, { reason: 'Twice' }, true],
    ['askToReverse', () => api.askToReverse(ID, 'Twice', write), `POST /finance/journal-batches/${ID}/reverse`, { reason: 'Twice' }, false],
  ]

  it.each(cases)('%s names the change, and the version when there is one', async (_, act, line, body, isVersioned) => {
    const calls = stubFetch()
    await act()
    const [call] = calls
    const headers = new Headers(call.init.headers)
    expect(`${call.init.method} ${call.url}`).toBe(line)
    expect(JSON.parse(String(call.init.body))).toEqual(body)
    expect(headers.get('Idempotency-Key')).toBe('intent-1')
    expect(headers.get('If-Match')).toBe(isVersioned ? '"3"' : null)
  })
})

it('asks for the trial balance of one day', async () => {
  const calls = stubFetch({ rows: [] })
  await api.trialBalance('2026-03-31')
  expect(calls[0].url).toBe('/finance/trial-balance?as_of=2026-03-31')
})
