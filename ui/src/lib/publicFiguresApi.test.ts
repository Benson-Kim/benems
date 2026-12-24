import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPublicFiguresApi, toFigureSet } from './publicFiguresApi'
import type { DutyScope } from './missionTypes'
import { signInSession, signOutSession } from './session'

const BASE = 'https://app.test/api/v1'
const api = createPublicFiguresApi(BASE)
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const set = (over: Record<string, unknown> = {}) => ({
  source: 'graduates',
  title: 'Graduates',
  coverage: 'Everyone who completed the programme',
  definition_version: '1',
  as_of: '2026-03-04T08:00:00Z',
  published_at: null,
  total: { label: 'Total', value: null, text: 'Suppressed' },
  tables: [{ key: 'year', title: 'By year', definition: '', cells: [{ label: '2024', value: 12, text: '12' }] }],
  ...over,
})

afterEach(() => {
  signOutSession()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('public figures', () => {
  it('shows the server’s wording and never a figure of its own', () => {
    const read = toFigureSet(set())
    expect(read.total).toEqual({ label: 'Total', text: 'Suppressed' })
    expect(read.tables[0].cells).toEqual([{ label: '2024', text: '12' }])
  })

  it('refuses figures without wording rather than showing a blank', () => {
    expect(() => toFigureSet(set({ total: { label: 'Total', value: 3 } }))).toThrow('cannot read')
  })

  const signIn = (role: string, scope: DutyScope[] = [{ kind: 'ORGANIZATION' }]) => {
    signOutSession()
    signInSession({ memberId: 'TM-0001', name: 'Amina Wanjiru', initials: 'AW', role, scope, grantExpiresAt: null })
  }

  it('prepares one draft however often the same request is sent', async () => {
    vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
    const draft = { id: 'p-1', status: 'draft', prepared_by_id: 'x', expires_at: null, figures: set() }
    const send = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => reply(draft, 201))
    signIn('Content editor')
    await api.prepare('graduates', 'key-1')
    await api.prepare('graduates', 'key-1')
    expect(send.mock.calls.map(([, init]) => new Headers(init?.headers).get('Idempotency-Key'))).toEqual(['key-1', 'key-1'])
  })

  it('lets nobody without a part in publishing, or without the whole organization, settle a draft', async () => {
    const send = vi.spyOn(globalThis, 'fetch')
    signIn('Event coordinator')
    await expect(api.discard('p-1', 'k')).rejects.toThrow()
    signIn('Content approver', [{ kind: 'EVENT', eventId: 'e-1' }])
    await expect(api.publish('p-1', 'k')).rejects.toThrow()
    await expect(api.discard('p-1', 'k')).rejects.toThrow()
    signIn('Content editor', [{ kind: 'EVENT', eventId: 'e-1' }])
    await expect(api.prepare('graduates', 'k')).rejects.toThrow()
    expect(send).not.toHaveBeenCalled()
  })

  it('stops a read whose screen has closed', async () => {
    const received: AbortSignal[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation((_url, init) => {
      const signal = init?.signal as AbortSignal
      received.push(signal)
      return new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(signal.reason as Error)))
    })
    signIn('Content editor')
    const screen = new AbortController()
    const settled = Promise.allSettled([api.published(screen.signal), api.sources(screen.signal), api.list(null, screen.signal)])
    await vi.waitFor(() => expect(received).toHaveLength(3))
    screen.abort()
    expect((await settled).map((r) => r.status)).toEqual(['rejected', 'rejected', 'rejected'])
  })

  it('lets only an approver publish, and explains a draft someone else settled first', async () => {
    vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
    const send = vi.spyOn(globalThis, 'fetch').mockResolvedValue(reply({ error: { code: 'conflict', message: 'x' } }, 409))
    signIn('Content editor')
    await expect(api.publish('p-1', 'k')).rejects.toThrow('approver')
    expect(send).not.toHaveBeenCalled()
    signIn('Content approver')
    await expect(api.publish('p-1', 'k')).rejects.toThrow('already published, discarded or replaced')
  })
})
