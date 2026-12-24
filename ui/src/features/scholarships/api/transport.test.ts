import { afterEach, describe, expect, it, vi } from 'vitest'
import { ConflictError } from '@/lib/storeTypes'
import { createPortalApi, ownerOnly, PREVIEW_IS_READ_ONLY } from './portalApi'
import { createStaffApi } from './staffApi'

const BASE = 'https://app.test/api/v1'
const ID = '11111111-2222-4333-8444-555555555555'

function stubFetch(status = 200, body: unknown = {}) {
  const calls: { url: string; init: RequestInit }[] = []
  vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    calls.push({ url: String(url).replace(BASE, ''), init: init ?? {} })
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  return calls
}
const header = (init: RequestInit, name: string) => new Headers(init.headers).get(name)

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const staff = createStaffApi(BASE)
const portal = createPortalApi(BASE)

describe('changes sent to the server', () => {
  it('name the version they were made against and carry one key', async () => {
    const calls = stubFetch()
    const input = { recommendation: 'AWARD' as const, rationale: 'Clear need', case_revision: 2, expected_application_version: 7 }
    await staff.submitReview(ID, input, { key: 'intent-1', version: 3 })
    expect(calls[0].url).toBe(`/review-assignments/${ID}/reviews`)
    expect(calls[0].init.method).toBe('POST')
    expect(header(calls[0].init, 'If-Match')).toBe('"3"')
    expect(header(calls[0].init, 'Idempotency-Key')).toBe('intent-1')
    expect(JSON.parse(String(calls[0].init.body))).toEqual(input)
  })

  it('send no version when there is nothing to have changed yet', async () => {
    const calls = stubFetch()
    await portal.start({ graduateId: ID, isPreview: false }, { cycle_id: ID, course_label: 'BSc' }, { key: 'intent-2' })
    expect(header(calls[0].init, 'If-Match')).toBeNull()
    expect(header(calls[0].init, 'Idempotency-Key')).toBe('intent-2')
  })

  it('come back as a conflict when the record moved on', async () => {
    stubFetch(412, { error: { code: 'stale_version', message: 'Changed.' } })
    await expect(staff.moveAward(ID, 'HOLD', 'Paused', { key: 'k', version: 1 })).rejects.toBeInstanceOf(ConflictError)
  })
})

describe('reads', () => {
  it('leave out empty filters and escape what is typed', async () => {
    const calls = stubFetch(200, { items: [], next_cursor: null })
    await staff.listApplications({ search: 'a&state=DRAFT', cycleId: '', state: '', sort: 'created_at' }, null)
    expect(calls[0].url).toBe('/scholarship-applications?search=a%26state%3DDRAFT&sort=created_at&limit=25')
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
    const page = new AbortController()
    const reads = Promise.allSettled([staff.listCycles(null, page.signal), portal.listMine('', null, page.signal)])
    await vi.waitFor(() => expect(signals).toHaveLength(2))
    expect(signals.map((signal) => signal?.aborted)).toEqual([false, false])
    page.abort()
    expect(signals.map((signal) => signal?.aborted)).toEqual([true, true])
    expect((await reads).map((read) => read.status)).toEqual(['rejected', 'rejected'])
  })
})

describe('a previewer', () => {
  it('sends nothing at all', async () => {
    const calls = stubFetch()
    const guarded = ownerOnly(portal)
    const access = { graduateId: ID, isPreview: true }
    await expect(guarded.start(access, { cycle_id: ID, course_label: 'BSc' }, { key: 'k' })).rejects.toThrow(PREVIEW_IS_READ_ONLY)
    await expect(guarded.revise(access, ID, { summary: 'Changed' }, { key: 'k', version: 1 })).rejects.toThrow(PREVIEW_IS_READ_ONLY)
    await expect(guarded.move(access, ID, { action: 'SUBMIT' }, { key: 'k', version: 1 })).rejects.toThrow(PREVIEW_IS_READ_ONLY)
    expect(calls).toEqual([])
  })
})
