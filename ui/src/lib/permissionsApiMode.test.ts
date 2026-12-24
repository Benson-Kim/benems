import { beforeEach, describe, expect, it, vi } from 'vitest'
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
  vi.resetModules()
  vi.unstubAllGlobals()
  stubMemoryStorage()
})

describe('what the server lets each role open', () => {
  it('offers conversations only to roles that may read them', async () => {
    const { canAccessPage } = await import('./permissions')
    expect(canAccessPage(actor('Mentor or survey coordinator'), 'Dashboard', '/messages')).toBe(true)
    expect(canAccessPage(actor('Scholarship reviewer'), 'Dashboard', '/messages')).toBe(false)
    expect(canAccessPage(actor('Scholarship reviewer'), 'Dashboard', '/')).toBe(true)
  })

  it('sends someone without the beneficiaries section back to the education page', async () => {
    const { signInSession } = await import('./session')
    const { educationHref } = await import('@/features/education/educationRecords')
    signInSession(actor('School liaison'))
    expect(educationHref('b 1')).toBe('/education?beneficiary=b%201')
    signInSession(actor('Records steward'))
    expect(educationHref('b 1')).toBe('/beneficiaries/b%201?tab=education')
  })

  it('stops short of a far-off page instead of reading everything before it', async () => {
    const { signInSession } = await import('./session')
    signInSession(actor('Records steward'))
    const pages: Record<string, Reply> = {}
    for (let n = 0; n < 50; n += 1) {
      const cursor = n === 0 ? '' : `&cursor=c${n}`
      pages[`GET /beneficiaries?archived=false&limit=10${cursor}`] = { body: { items: [], next_cursor: `c${n + 1}` } }
    }
    const sent = stubServer(pages)
    const { fetchServerBeneficiaries } = await import('@/features/beneficiaries/serverBeneficiaries')
    const page = await fetchServerBeneficiaries({ search: '', stage: 'all', status: 'all', school: 'all', archived: false, page: 9999, pageSize: 10, sort: null })
    expect(page.more).toBe(true)
    expect(sent.length).toBeLessThanOrEqual(6)
  })
})
