import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPublicFiguresApi, toFigureSet } from './publicFiguresApi'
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

  it('lets only an approver publish, and explains a draft someone else settled first', async () => {
    vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
    const send = vi.spyOn(globalThis, 'fetch').mockResolvedValue(reply({ error: { code: 'conflict', message: 'x' } }, 409))
    const signIn = (role: string) =>
      signInSession({ memberId: 'TM-0001', name: 'Amina Wanjiru', initials: 'AW', role, scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
    signIn('Content editor')
    await expect(api.publish('p-1', 'k')).rejects.toThrow('approver')
    expect(send).not.toHaveBeenCalled()
    signOutSession()
    signIn('Content approver')
    await expect(api.publish('p-1', 'k')).rejects.toThrow('already published, discarded or replaced')
  })
})
