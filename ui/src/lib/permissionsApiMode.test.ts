import { beforeEach, describe, expect, it, vi } from 'vitest'
import { educationHref } from '@/features/education/educationRecords'
import { fetchServerBeneficiaries } from '@/features/beneficiaries/serverBeneficiaries'
import { primaryNav, secondaryNav } from './nav'
import { can, canAccessPage, rolesForAction } from './permissions'
import { signInSession } from './session'
import { stubMemoryStorage } from './testStorage'
import { stubServer, type Reply } from './testServer'

vi.mock('./apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const actor = (role: string) => ({ role, scope: [{ kind: 'ORGANIZATION' as const }], memberId: 'm-1', accountId: 'a-1', name: 'Sam Staff', initials: 'SS' })

beforeEach(() => {
  vi.unstubAllGlobals()
  stubMemoryStorage()
})

describe('what the server lets each role open', () => {
  it('offers conversations only to roles that may read them', () => {
    expect(canAccessPage(actor('Mentor or survey coordinator'), 'Dashboard', '/messages')).toBe(true)
    expect(canAccessPage(actor('Scholarship reviewer'), 'Dashboard', '/messages')).toBe(false)
    expect(canAccessPage(actor('Scholarship reviewer'), 'Dashboard', '/')).toBe(true)
  })

  const opened = (role: string) =>
    [...primaryNav, ...secondaryNav].flatMap(({ label, pages }) => pages.filter(({ href }) => canAccessPage(actor(role), label, href)).map(({ href }) => href))

  it.each(['Committee observer', 'External guest'])('opens committees and settings to a %s, and no other page', (role) => {
    expect(opened(role)).toEqual(['/committees', '/settings'])
  })

  it('opens encrypted conversations to a committee member as well', () => {
    expect(opened('Committee member')).toEqual(['/chat', '/chat/devices', '/committees', '/settings'])
  })

  it.each(['Finance officer', 'Finance approver'])('opens the general ledger to a %s of the whole organization', (role) => {
    expect(opened(role)).toEqual(['/ledger', '/chat', '/chat/devices', '/committees', '/settings'])
  })

  it('keeps the general ledger from system admins and from finance staff of one committee', () => {
    expect(opened('System Admin')).not.toContain('/ledger')
    expect(canAccessPage({ ...actor('Finance officer'), scope: [] }, 'Finance', '/ledger')).toBe(false)
  })

  it('opens encrypted conversations to people outside the office, and reports to custodians only', () => {
    for (const role of ['Graduate', 'Guardian proxy', 'School representative', 'Donor partner']) {
      expect(opened(role)).toEqual(expect.arrayContaining(['/chat', '/chat/devices']))
      expect(can(actor(role), 'chat.openRoom')).toBe(false)
    }
    const custodians = ['System Admin', 'Safeguarding focal point', 'Leadership coordinator', 'Graduate'].filter((role) => opened(role).includes('/chat/reports'))
    expect(custodians).toEqual(['System Admin', 'Safeguarding focal point'])
  })

  it('lets the same roles chat, start a conversation and handle reports as the server does', () => {
    const files = import.meta.glob<string>('../../../api/tests/chat/who_may_chat.json', { query: '?raw', import: 'default', eager: true })
    const server = JSON.parse(Object.values(files)[0]) as Record<string, string[]>
    expect(Object.keys(server)).toEqual(['chat.openRoom', 'chat.safeguard', 'chat.use'])
    for (const action of ['chat.openRoom', 'chat.safeguard', 'chat.use'] as const) expect([...rolesForAction(action)].sort()).toEqual(server[action])
  })

  it('opens new adults to those who follow them', () => {
    const opens = (role: string) => canAccessPage(actor(role), 'Beneficiaries', '/majority-transitions')
    expect(['System Admin', 'Leadership coordinator', 'Records steward', 'Scholarship coordinator'].map(opens)).toEqual([true, true, true, false])
  })

  it('opens merge requests to those who may ask for one', () => {
    const opens = (role: string) => canAccessPage(actor(role), 'Beneficiaries', '/merge-requests')
    expect(['System Admin', 'Leadership coordinator', 'Records steward', 'Scholarship coordinator', 'Mentor / survey coordinator'].map(opens)).toEqual([true, true, true, true, false])
  })

  it('sends someone without the beneficiaries section back to the education page', () => {
    signInSession(actor('School liaison'))
    expect(educationHref('b 1')).toBe('/education?beneficiary=b%201')
    signInSession(actor('Records steward'))
    expect(educationHref('b 1')).toBe('/beneficiaries/b%201?tab=education')
  })

  it('stops short of a far-off page instead of reading everything before it', async () => {
    signInSession(actor('Records steward'))
    const pages: Record<string, Reply> = {}
    for (let n = 0; n < 50; n += 1) {
      const cursor = n === 0 ? '' : `&cursor=c${n}`
      pages[`GET /beneficiaries?archived=false&limit=10${cursor}`] = { body: { items: [], next_cursor: `c${n + 1}` } }
    }
    const sent = stubServer(pages)
    const page = await fetchServerBeneficiaries({ search: '', stage: 'all', status: 'all', school: 'all', archived: false, page: 9999, pageSize: 10, sort: null })
    expect(page.more).toBe(true)
    expect(sent.length).toBeLessThanOrEqual(6)
  })
})
