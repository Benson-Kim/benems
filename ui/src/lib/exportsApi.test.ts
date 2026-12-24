import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createExportsApi, noteProblem, purposeProblem, toExport, type ExportDataset } from './exportsApi'
import { StepUpRequiredError } from './errors'
import * as fileSave from './fileSave'
import { signInSession, signOutSession } from './session'

const BASE = 'https://app.test/api/v1'
const api = createExportsApi(BASE)
const PURPOSE = 'Annual report to the board'

type Call = { url: string; init: RequestInit }
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
function stubFetch(...responses: Response[]) {
  const calls: Call[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    calls.push({ url: String(url), init: init ?? {} })
    const next = responses.shift()
    if (!next) throw new Error(`Unexpected request to ${String(url)}`)
    return next
  })
  return calls
}

const OTHER = '9c1f0a1b-2c3d-4e5f-8a4d-3f2b8c1e6a4d'
const ME = '3f2b8c1e-6a4d-4e2b-9c1f-0a1b2c3d4e5f'
const row = (over: Record<string, unknown> = {}) => ({
  id: 'x-1',
  requested_by_id: OTHER,
  dataset: 'people',
  dataset_label: 'People',
  columns: ['Name'],
  format: 'csv',
  purpose: PURPOSE,
  sensitivity: 'personal',
  row_count: 3,
  approval_required: false,
  status: 'ready',
  decision_note: '',
  created_at: '2026-03-04T08:00:00Z',
  expires_at: '2026-03-05T08:00:00Z',
  download_count: 0,
  ...over,
})

const dataset: ExportDataset = {
  key: 'people',
  label: 'People',
  rowScope: 'Everyone',
  withheld: [],
  columns: [
    { key: 'name', label: 'Name', sensitivity: 'personal' },
    { key: 'health', label: 'Health', sensitivity: 'sensitive' },
    { key: 'concern', label: 'Concern', sensitivity: 'safeguarding' },
  ],
}

const signIn = (role: string) =>
  signInSession({ memberId: 'TM-0001', accountId: ME, name: 'Amina Wanjiru', initials: 'AW', role, scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })

beforeEach(() => {
  vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
  signIn('Records steward')
})
afterEach(() => {
  signOutSession()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('requesting an export', () => {
  it('leaves sensitive and safeguarding columns out unless they are chosen', async () => {
    const calls = stubFetch(reply(row(), 201), reply(row(), 201))
    await api.create({ dataset, format: 'csv', purpose: ` ${PURPOSE} `, sensitiveColumns: [] }, 'key-1')
    await api.create({ dataset, format: 'csv', purpose: PURPOSE, sensitiveColumns: ['concern'] }, 'key-2')
    const bodies = calls.map((c) => JSON.parse(String(c.init.body)) as Record<string, unknown>)
    expect(bodies[0]).toEqual({ dataset: 'people', format: 'csv', purpose: PURPOSE, columns: ['name'] })
    expect(bodies[1].columns).toEqual(['name', 'concern'])
    expect(new Headers(calls[0].init.headers).get('Idempotency-Key')).toBe('key-1')
  })

  it('refuses an unclear purpose, and a role without export, before anything is sent', async () => {
    const calls = stubFetch()
    await expect(api.create({ dataset, format: 'csv', purpose: 'short', sensitiveColumns: [] }, 'k')).rejects.toThrow('at least 10')
    signOutSession()
    signIn('Content editor')
    await expect(api.create({ dataset, format: 'csv', purpose: PURPOSE, sensitiveColumns: [] }, 'k')).rejects.toThrow('export permission')
    await expect(api.listWaiting()).rejects.toThrow()
    expect(calls).toHaveLength(0)
  })

  it('passes a step-up refusal on, so the gate can ask and try again', async () => {
    stubFetch(reply({ error: { code: 'step_up_required', message: 'Confirm it is you.' } }, 403))
    await expect(api.create({ dataset, format: 'csv', purpose: PURPOSE, sensitiveColumns: [] }, 'k')).rejects.toBeInstanceOf(StepUpRequiredError)
  })
})

describe('downloading an export', () => {
  it('saves the server’s bytes under a name and type this app chooses', async () => {
    const saved = vi.spyOn(fileSave, 'triggerDownload').mockImplementation(() => {})
    const calls = stubFetch(new Response('"Name"\r\n', { status: 200, headers: { 'Content-Type': 'application/octet-stream' } }))
    await api.download(toExport(row()))
    expect(calls[0].url).toBe(`${BASE}/exports/x-1/download`)
    expect(calls[0].init.method).toBe('POST')
    const [name, blob] = saved.mock.calls[0]
    expect(name).toBe('people-2026-03-04.csv')
    expect(blob.type).toBe('text/csv;charset=utf-8')
    expect(await blob.text()).toBe('"Name"\r\n')
  })

  it.each([404, 409])('saves nothing when the server answers %i', async (status) => {
    const saved = vi.spyOn(fileSave, 'triggerDownload').mockImplementation(() => {})
    stubFetch(reply({ error: { code: 'x', message: 'no' } }, status))
    await expect(api.download(toExport(row()))).rejects.toThrow('no longer available')
    expect(saved).not.toHaveBeenCalled()
  })
})

describe('deciding on an export', () => {
  it('refuses your own request before anything is sent', async () => {
    const calls = stubFetch(reply(row({ status: 'queued' })))
    await expect(api.decide(toExport(row({ requested_by_id: ME.toUpperCase() })), 'approve', 'Checked', 'k')).rejects.toThrow('Someone else')
    expect(calls).toHaveLength(0)
    expect((await api.decide(toExport(row()), 'approve', 'Checked', 'k')).status).toBe('queued')
    expect(calls[0].url).toBe(`${BASE}/exports/x-1/approve`)
  })
})

describe('reading exports', () => {
  it('stops a read whose screen has closed', async () => {
    const received: AbortSignal[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation((_url, init) => {
      const signal = init?.signal as AbortSignal
      received.push(signal)
      return new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(signal.reason as Error)))
    })
    const screen = new AbortController()
    const reads = [api.datasets(screen.signal), api.listOwn(null, screen.signal), api.listWaiting(null, screen.signal)]
    const settled = Promise.allSettled(reads)
    await vi.waitFor(() => expect(received).toHaveLength(3))
    screen.abort()
    expect((await settled).map((r) => r.status)).toEqual(['rejected', 'rejected', 'rejected'])
    expect(received.every((signal) => signal.aborted)).toBe(true)
  })

  it('follows the server’s cursor', async () => {
    const calls = stubFetch(reply({ items: [row()], next_cursor: 'next' }), reply({ items: [], next_cursor: null }))
    expect((await api.listOwn()).nextCursor).toBe('next')
    expect((await api.listOwn('next')).nextCursor).toBeNull()
    expect(new URL(calls[1].url).searchParams.get('cursor')).toBe('next')
  })

  it('refuses a status or file type it does not know', () => {
    expect(() => toExport(row({ status: 'odd' }))).toThrow('cannot read')
    expect(() => toExport(row({ format: 'doc' }))).toThrow('cannot read')
    expect(() => toExport(row({ requested_by_id: null }))).toThrow('cannot read')
  })

  it('checks reasons like the server does', () => {
    expect(purposeProblem(PURPOSE)).toBeNull()
    expect(purposeProblem(`${PURPOSE}\u202E`)).toContain('hidden')
    expect(noteProblem('ok')).toContain('at least 3')
    expect(noteProblem('x'.repeat(1001))).toContain('1000')
  })
})
