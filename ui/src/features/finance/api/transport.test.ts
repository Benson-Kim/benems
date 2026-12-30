import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ConflictError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import { createFinanceApi } from './financeApi'

const BASE = 'https://app.test/api/v1'
const ID = '11111111-2222-4333-8444-555555555555'
const EVENT = '66666666-7777-4888-8999-aaaaaaaaaaaa'
const api = createFinanceApi(BASE)

function stubFetch(status = 200, ...bodies: unknown[]) {
  const calls: { url: string; init: RequestInit }[] = []
  vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    calls.push({ url: String(url).replace(BASE, ''), init: init ?? {} })
    const body = bodies[Math.min(calls.length, bodies.length) - 1] ?? {}
    return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  return calls
}
const header = (init: RequestInit, name: string) => new Headers(init.headers).get(name)
const bodyOf = (init: RequestInit) => (init.body ? (JSON.parse(String(init.body)) as unknown) : null)

beforeEach(() => {
  stubMemoryStorage()
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const options = { key: 'intent-1', version: 3 }
const reason = 'Entered twice'

describe('changes to what is already there', () => {
  const line = `/finance/budget-lines/${ID}`
  const record = `/finance/records/${ID}`
  const allocation = `/finance/allocations/${ID}`
  const pool = `/finance/pools/${ID}`
  const withdrawal = `/finance/pool-withdrawals/${ID}`
  const paying = { fund_pool_id: 'p1', reference: 'TT-9' }
  const cases: [string, () => Promise<unknown>, string, unknown][] = [
    ['updateLine', () => api.updateLine(ID, { planned_minor: 5 }, options), `PATCH ${line}`, { planned_minor: 5 }],
    ['archiveLine', () => api.archiveLine(ID, reason, options), `POST ${line}/archive`, { reason }],
    ['restoreLine', () => api.restoreLine(ID, options), `POST ${line}/restore`, {}],
    ['deleteLine', () => api.deleteLine(ID, options), `DELETE ${line}`, null],
    ['updateRecord', () => api.updateRecord(ID, { receipt_document_id: 'f1' }, options), `PATCH ${record}`, { receipt_document_id: 'f1' }],
    ['archiveRecord', () => api.archiveRecord(ID, reason, options), `POST ${record}/archive`, { reason }],
    ['restoreRecord', () => api.restoreRecord(ID, options), `POST ${record}/restore`, {}],
    ['updateAllocation', () => api.updateAllocation(ID, { amount_minor: 5 }, options), `PATCH ${allocation}`, { amount_minor: 5 }],
    ['approveAllocation', () => api.approveAllocation(ID, options), `POST ${allocation}/approve`, {}],
    ['withdrawApproval', () => api.withdrawApproval(ID, reason, options), `POST ${allocation}/withdraw-approval`, { reason }],
    ['disburseAllocation', () => api.disburseAllocation(ID, paying, options), `POST ${allocation}/disburse`, paying],
    ['archiveAllocation', () => api.archiveAllocation(ID, reason, options), `POST ${allocation}/archive`, { reason }],
    ['restoreAllocation', () => api.restoreAllocation(ID, options), `POST ${allocation}/restore`, {}],
    ['deleteAllocation', () => api.deleteAllocation(ID, options), `DELETE ${allocation}`, null],
    ['updatePool', () => api.updatePool(ID, { name: 'B' }, options), `PATCH ${pool}`, { name: 'B' }],
    ['archivePool', () => api.archivePool(ID, reason, options), `POST ${pool}/archive`, { reason }],
    ['restorePool', () => api.restorePool(ID, options), `POST ${pool}/restore`, {}],
    ['approveWithdrawal', () => api.approveWithdrawal(ID, '', options), `POST ${withdrawal}/approve`, { note: '' }],
    ['rejectWithdrawal', () => api.rejectWithdrawal(ID, reason, options), `POST ${withdrawal}/reject`, { note: reason }],
    ['executeWithdrawal', () => api.executeWithdrawal(ID, options), `POST ${withdrawal}/execute`, {}],
  ]
  it.each(cases)('%s names its version and carries one key', async (_name, send, request, body) => {
    const calls = stubFetch()
    await send()
    const [{ url, init }] = calls
    expect(`${init.method} ${url}`).toBe(request)
    expect(header(init, 'If-Match')).toBe('"3"')
    expect(header(init, 'Idempotency-Key')).toBe('intent-1')
    expect(bodyOf(init)).toEqual(body)
  })

  it('come back as a conflict when the record moved on', async () => {
    stubFetch(412, { error: { code: 'stale_version', message: 'Changed.' } })
    await expect(api.approveAllocation(ID, options)).rejects.toBeInstanceOf(ConflictError)
  })

  it('accept an empty answer', async () => {
    stubFetch(204)
    await expect(api.deleteLine(ID, options)).resolves.toBeUndefined()
  })
})

describe('something new', () => {
  const money = { amount_minor: 100, reference: '' }
  const cases: [string, () => Promise<unknown>, string][] = [
    ['createLine', () => api.createLine(EVENT, { category: 'TRAVEL', description: 'Bus', currency: 'KES', planned_minor: 1 }, options), `/finance/events/${EVENT}/budget-lines`],
    ['createRecord', () => api.createRecord(EVENT, {} as never, options), `/finance/events/${EVENT}/records`],
    ['createAllocation', () => api.createAllocation(EVENT, {} as never, options), `/finance/events/${EVENT}/allocations`],
    ['createPool', () => api.createPool({ code: 'A', name: 'A', currency: 'KES' }, options), '/finance/pools'],
    ['deposit', () => api.deposit(ID, money, options), `/finance/pools/${ID}/deposits`],
    ['requestWithdrawal', () => api.requestWithdrawal(ID, { ...money, purpose: 'Rent' }, options), `/finance/pools/${ID}/withdrawals`],
  ]
  it.each(cases)('%s carries a key and no version', async (_name, send, url) => {
    const calls = stubFetch(201)
    await send()
    expect(`${calls[0].init.method} ${calls[0].url}`).toBe(`POST ${url}`)
    expect(header(calls[0].init, 'Idempotency-Key')).toBe('intent-1')
    expect(header(calls[0].init, 'If-Match')).toBeNull()
  })
})

describe('reads', () => {
  it('follow every page of an event’s money', async () => {
    const calls = stubFetch(200, { items: [{ id: 'a' }], next_cursor: 'c 2' }, { items: [{ id: 'b' }], next_cursor: null })
    expect(await api.listLines(EVENT, false)).toEqual({ items: [{ id: 'a' }, { id: 'b' }], isPartial: false })
    expect(calls.map((call) => call.url)).toEqual([`/finance/events/${EVENT}/budget-lines?archived=false&limit=100`, `/finance/events/${EVENT}/budget-lines?archived=false&limit=100&cursor=c+2`])
  })

  it('stop at a limit, and say the list was cut short', async () => {
    const calls = stubFetch(200, { items: [{ id: 'a' }], next_cursor: 'more' })
    expect(await api.listAllocations(EVENT, true)).toMatchObject({ isPartial: true })
    expect(calls).toHaveLength(20)
    expect(calls[0].url).toBe(`/finance/events/${EVENT}/allocations?archived=true&limit=100`)
  })

  it('search for a student or schoolchild on the event the allocation belongs to', async () => {
    const found = { id: ID, name: 'Zawadi Child', code: 'KH-0001', school: 'Hilltop School', stage: 'Secondary student' }
    const calls = stubFetch(200, { items: [found] })
    expect(await api.listStudentChoices(EVENT, 'zawadi c')).toEqual({
      choices: [{ id: ID, name: 'Zawadi Child', detail: 'KH-0001, Secondary student, Hilltop School' }],
      isPartial: true,
    })
    expect(calls.map((call) => call.url)).toEqual([`/finance/events/${EVENT}/student-choices?search=zawadi+c`])
  })

  it('refuse an answer that is not a list', async () => {
    stubFetch(200, { message: 'hello' })
    await expect(api.listPools(false, null)).rejects.toThrow(/cannot read/)
  })

  it('stop when the page no longer needs them', async () => {
    const signals: (AbortSignal | null | undefined)[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          signals.push(init?.signal)
          init?.signal?.addEventListener('abort', () => reject(new DOMException('Stopped', 'AbortError')))
        }),
    )
    const control = new AbortController()
    const { signal } = control
    const reads = [
      api.listLines(EVENT, false, signal),
      api.listRecords(EVENT, false, signal),
      api.listAllocations(EVENT, false, signal),
      api.listPools(false, null, signal),
      api.listMovements(ID, null, signal),
      api.listWithdrawals(ID, null, signal),
      api.getReceipt(ID, signal),
    ]
    control.abort()
    const ended = await Promise.allSettled(reads)
    expect(ended.every((read) => read.status === 'rejected')).toBe(true)
    expect(signals).toHaveLength(reads.length)
    expect(signals.every((sent) => sent?.aborted)).toBe(true)
  })

  it('leave events the server does not keep alone', () => {
    expect(api.keepsEvent(EVENT)).toBe(true)
    expect(api.keepsEvent('MT-2027')).toBe(false)
  })
})

describe('receipts', () => {
  it('are registered to the event, then sent as they are', async () => {
    const calls = stubFetch(200, { id: 'f1', file_name: 'r.pdf', status: 'awaiting_upload', refusal: null })
    await api.addReceipt(EVENT, 'r.pdf', { key: 'k' })
    const file = new File(['%PDF'], 'r.pdf')
    await api.sendReceipt('f1', file)
    expect(bodyOf(calls[0].init)).toEqual({ purpose: 'receipt', file_name: 'r.pdf', scope_type: 'EVENT', scope_id: EVENT })
    expect(header(calls[0].init, 'Idempotency-Key')).toBe('k')
    expect(`${calls[1].init.method} ${calls[1].url}`).toBe('PUT /documents/f1/content')
    expect(calls[1].init.body).toBe(file)
  })

  it('are opened only through a token made for this once', async () => {
    const calls = stubFetch(200, { id: 'f1', file_name: 'r', kind: null, status: 'processing', refusal: null })
    await expect(api.openReceipt('f1')).rejects.toThrow(/cannot be opened yet/)
    expect(calls.map((call) => call.url)).toEqual(['/documents/f1'])
  })
})
