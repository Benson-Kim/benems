import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { signInSession } from '@/lib/session'
import { listOf, stubServer, type Reply } from '@/lib/testServer'
import { stubMemoryStorage } from '@/lib/testStorage'
import { fetchServerBeneficiaries } from '@/features/beneficiaries/serverBeneficiaries'
import { findSchool, loadSchools, schoolIdFor } from './serverSchools'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const school = (id: string, name: string, archived_at: string | null = null) => ({ id, code: id, name, category: 'Boarding', county: 'Meru', archived_at })
const CURRENT = 'GET /schools?limit=100'
const ARCHIVED = 'GET /schools?archived=true&limit=100'

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], memberId: 'm-1', accountId: 'a-1', name: 'Sam Staff', initials: 'SS' })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('schools from the server', () => {
  it('asks the server again on every load, so a new school shows after a refresh', async () => {
    const answers: Record<string, Reply> = { [CURRENT]: listOf(school('s1', 'Hilltop School')) }
    const sent = stubServer(answers)
    await expect(loadSchools()).resolves.toHaveLength(1)
    answers[CURRENT] = listOf(school('s1', 'Hilltop School'), school('s2', 'Riverside School'))
    await expect(loadSchools()).resolves.toHaveLength(2)
    expect(sent).toHaveLength(2)
  })

  it('stops with the screen that asked', async () => {
    stubServer({ [CURRENT]: listOf() })
    await expect(loadSchools({ signal: AbortSignal.abort() })).rejects.toThrow()
  })

  it('finds an archived school for a filter, and never for a save', async () => {
    const sent = stubServer({ [CURRENT]: listOf(), [ARCHIVED]: listOf(school('s9', 'Old Mission School', '2025-01-01T00:00:00Z')) })
    await expect(findSchool(' old mission school ', { orArchived: true })).resolves.toMatchObject({ id: 's9' })
    await expect(findSchool('Old Mission School')).resolves.toBeNull()
    await expect(schoolIdFor('Old Mission School')).rejects.toThrow(/No school called "Old Mission School"/)
    expect(sent.filter((r) => r.path.includes('archived=true'))).toHaveLength(1)
  })

  it('lists the beneficiaries of an archived school', async () => {
    const sent = stubServer({
      [CURRENT]: listOf(),
      [ARCHIVED]: listOf(school('s9', 'Old Mission School', '2025-01-01T00:00:00Z')),
      'GET /beneficiaries?school_id=s9&archived=false&limit=10': listOf(),
    })
    await fetchServerBeneficiaries({ search: '', stage: 'all', status: 'all', school: 'Old Mission School', archived: false, page: 1, pageSize: 10 })
    expect(sent.at(-1)?.path).toContain('school_id=s9')
  })
})
