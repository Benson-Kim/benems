import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { stubMemoryStorage } from '@/lib/testStorage'
import { createFxApi } from './fxApi'

const BASE = 'https://app.test/api/v1'
const ID = '11111111-2222-4333-8444-555555555555'
const api = createFxApi(BASE)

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
const rate = { base_currency: 'USD', quote_currency: 'KES', rate_scaled: 12_950_000_000, effective_date: '2026-03-10', quote_source: 'Central bank' } as const
const wire = { source_pool_id: 'a', dest_pool_id: 'b', rate_quote_id: 'q', functional_quote_id: null, source_debited_minor: 100, source_wire_fee_minor: 0, intermediary_fee_minor: 0, dest_receiving_fee_minor: 0, reference: '' }

const cases: [string, () => Promise<unknown>, string, unknown, boolean][] = [
  ['recordQuote', () => api.recordQuote(rate, write), 'POST /finance/fx-quotes', rate, false],
  ['approveQuote', () => api.approveQuote(ID, change), `POST /finance/fx-quotes/${ID}/approve`, {}, true],
  ['rejectQuote', () => api.rejectQuote(ID, 'Wrong day', change), `POST /finance/fx-quotes/${ID}/reject`, { reason: 'Wrong day' }, true],
  ['startTransfer', () => api.startTransfer(wire, write), 'POST /finance/fx-transfers', wire, false],
  ['approve', () => api.moveTransfer(ID, 'approve', change), `POST /finance/fx-transfers/${ID}/approve`, {}, true],
  ['settle', () => api.moveTransfer(ID, 'settle', change), `POST /finance/fx-transfers/${ID}/settle`, {}, true],
  ['cancelTransfer', () => api.cancelTransfer(ID, 'Wrong bank', change), `POST /finance/fx-transfers/${ID}/cancel`, { reason: 'Wrong bank' }, true],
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

it('asks for the one rate in use, and says when there is none', async () => {
  const calls = stubFetch({ items: [], next_cursor: null })
  expect(await api.latestQuote('USD', 'KES')).toBeNull()
  expect(calls[0].url).toBe('/finance/fx-quotes?base_currency=USD&quote_currency=KES&in_use=true&limit=1')
})

it('reads the lots of one pool', async () => {
  const calls = stubFetch({ items: [], next_cursor: null })
  await api.listLots(ID, 'next')
  expect(calls[0].url).toBe(`/finance/pools/${ID}/fx-lots?limit=25&cursor=next`)
})
