import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { beneficiaryStore, createBeneficiary, updateBeneficiary, archiveBeneficiary, restoreBeneficiary, fetchBeneficiary, fetchBeneficiaries } from '@/lib/beneficiaryList'
import { ConflictError } from '@/lib/mockStore'
import { signInSession } from '@/lib/session'
import { changeBeneficiaryStatus, saveBeneficiaryDetails } from '@/lib/statusHistory'
import { listOf, stubServer, type Reply } from '@/lib/testServer'
import { stubMemoryStorage } from '@/lib/testStorage'
import { fetchBeneficiaryTimeline } from '@/lib/timeline'
import { StatusNotSavedError, fetchServerGraduates, requestServerMerge } from './serverBeneficiaries'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const ID = '6f1c0a52-0000-4000-8000-000000000001'
const RECORD = `/beneficiaries/${ID}`
const row = (over: object = {}) => ({
  id: ID,
  kh_code: 'KH-1001',
  full_name: 'Amina Test',
  stage: 'Secondary student',
  status: 'Active',
  school_id: 's1',
  school_name: 'Hilltop School',
  level: 'Form 2',
  county: 'Meru',
  case_owner: 'Sam Staff',
  last_contact_on: null,
  version: 4,
  archived_at: null,
  archive_reason: '',
  ...over,
})
const refusal = (status: number, code: string, message: string): Reply => ({ status, body: { status, error: { code, message } } })

/** The record as the person opened it; the requests of the test itself follow. */
async function opened(answers: Record<string, Reply>) {
  const table: Record<string, Reply> = { [`GET ${RECORD}`]: { body: row() }, ...answers }
  const sent = stubServer(table)
  const record = await beneficiaryStore.refreshOne(ID)
  if (!record) throw new Error('The record did not load.')
  sent.length = 0
  return { record, sent, table }
}

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], memberId: 'm-1', accountId: 'a-1', name: 'Sam Staff', initials: 'SS' })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('saving a beneficiary on the server', () => {
  it('sends the version and the key without reading the record first', async () => {
    const { record, sent } = await opened({ [`PATCH ${RECORD}`]: { body: row({ version: 5, level: 'Form 3' }) } })
    await expect(updateBeneficiary(ID, 4, { level: 'Form 3', county: 'Meru' }, { opened: record, idempotencyKey: 'key-a' })).resolves.toMatchObject({ version: 5 })
    expect(sent).toHaveLength(1)
    expect(sent[0]).toMatchObject({ method: 'PATCH', key: 'key-a', body: { level: 'Form 3' } })
    expect(sent[0].ifMatch).toContain('4')
  })

  it('saves a status changed among the details and leaves the history to the server', async () => {
    const { record, sent } = await opened({
      [`PATCH ${RECORD}`]: { body: row({ version: 5, level: 'Form 3' }) },
      [`POST ${RECORD}/status`]: { body: row({ version: 6, level: 'Form 3', status: 'On Hold' }) },
    })
    const saved = await saveBeneficiaryDetails(record, { level: 'Form 3', status: 'On Hold' }, { idempotencyKey: 'key-a' })
    expect(saved).toMatchObject({ version: 6, level: 'Form 3', status: 'On Hold' })
    expect(sent.map((r) => [r.method, r.path, r.key, r.body])).toEqual([
      ['PATCH', RECORD, 'key-a', { level: 'Form 3' }],
      ['POST', `${RECORD}/status`, 'key-a', { status: 'On Hold', effective_on: null, note: '' }],
    ])
  })

  it('leaves a stale version for the server to refuse', async () => {
    const { record } = await opened({ [`PATCH ${RECORD}`]: refusal(412, 'precondition_failed', 'Changed.') })
    await expect(updateBeneficiary(ID, 4, { level: 'Form 3' }, { opened: record })).rejects.toBeInstanceOf(ConflictError)
  })

  it('keeps the saved details when the status fails, and retries only the status under the same key', async () => {
    const changes = { level: 'Form 3', status: 'On Hold' as const }
    const saved = row({ version: 5, level: 'Form 3' })
    const { record, sent, table } = await opened({
      [`PATCH ${RECORD}`]: { body: saved },
      [`POST ${RECORD}/status`]: refusal(409, 'conflict', 'That status is not allowed.'),
    })
    const failure = await updateBeneficiary(ID, 4, changes, { opened: record, idempotencyKey: 'key-a' }).catch((err: unknown) => err)
    expect(failure).toBeInstanceOf(StatusNotSavedError)
    expect(beneficiaryStore.get(ID)).toMatchObject({ version: 5, level: 'Form 3', status: 'Active' })

    table[`POST ${RECORD}/status`] = { body: { ...saved, version: 6, status: 'On Hold' } }
    sent.length = 0
    const base = (failure as StatusNotSavedError).saved
    await expect(updateBeneficiary(ID, base.version, changes, { opened: base, idempotencyKey: 'key-a' })).resolves.toMatchObject({ version: 6, status: 'On Hold' })
    expect(sent.map((r) => [r.method, r.path, r.key])).toEqual([['POST', `${RECORD}/status`, 'key-a']])
    expect(sent[0].ifMatch).toContain('5')
  })

  it('does not say that the status was not saved when nobody knows', async () => {
    const { record } = await opened({
      [`PATCH ${RECORD}`]: { body: row({ version: 5, level: 'Form 3' }) },
      [`POST ${RECORD}/status`]: { status: 504, body: null },
    })
    const failure = await updateBeneficiary(ID, 4, { level: 'Form 3', status: 'On Hold' }, { opened: record, idempotencyKey: 'key-a' }).catch((err: unknown) => err)
    expect(failure).toBeInstanceOf(StatusNotSavedError)
    expect((failure as Error).message).toMatch(/^The other details were saved\. The server did not answer about the status, so it may or may not have been saved\./)
    expect((failure as Error).message).not.toContain('was not')
  })

  it('sends a birth date with the other details, and once only when the status has to be tried again', async () => {
    const born = { date: '2005-03-14', year: null }
    const { record, sent, table } = await opened({
      [`PATCH ${RECORD}`]: { body: row({ version: 5, birth_details: 'recorded' }) },
      [`POST ${RECORD}/status`]: { status: 504, body: null },
    })
    const changes = { status: 'On Hold' as const, born }
    const failure = await updateBeneficiary(ID, 4, changes, { opened: record, idempotencyKey: 'key-a' }).catch((err: unknown) => err)
    expect(sent[0]).toMatchObject({ method: 'PATCH', body: { date_of_birth: '2005-03-14', birth_year: null } })
    expect(beneficiaryStore.get(ID)).toMatchObject({ birthDetails: 'recorded' })
    expect(beneficiaryStore.get(ID)?.born).toBeUndefined()

    table[`POST ${RECORD}/status`] = { body: row({ version: 6, status: 'On Hold' }) }
    sent.length = 0
    const base = (failure as StatusNotSavedError).saved
    await updateBeneficiary(ID, base.version, changes, { opened: base, idempotencyKey: 'key-a' })
    expect(sent.map((r) => [r.method, r.path])).toEqual([['POST', `${RECORD}/status`]])
  })

  it('sends a birth date with a new student, and keeps it out of the page’s store', async () => {
    const sent = stubServer({ 'GET /schools?limit=100': listOf({ id: 's1', name: 'Hilltop School' }), 'POST /beneficiaries': { status: 201, body: row({ version: 1, birth_details: 'recorded' }) } })
    const born = { date: '2010-03-14', year: null }
    await createBeneficiary({ name: 'Amina Test', stage: 'Secondary student', school: 'Hilltop School', level: 'Form 2', county: 'Meru', caseOwner: 'Sam Staff', status: 'Active', lastContact: 'No contact yet', born }, { idempotencyKey: 'key-a' })
    expect(sent.find((r) => r.method === 'POST')).toMatchObject({ key: 'key-a', body: { full_name: 'Amina Test', date_of_birth: '2010-03-14' } })
    expect(beneficiaryStore.get(ID)).toMatchObject({ birthDetails: 'recorded' })
    expect(beneficiaryStore.get(ID)?.born).toBeUndefined()
  })

  it('sends a year alone in place of a date', async () => {
    const { record, sent } = await opened({ [`PATCH ${RECORD}`]: { body: row({ version: 5 }) } })
    await updateBeneficiary(ID, 4, { born: { date: null, year: 2004 } }, { opened: record })
    expect(sent[0].body).toEqual({ date_of_birth: null, birth_year: 2004 })
  })

  it('passes the key on with every other change', async () => {
    const { record, sent } = await opened({
      [`POST ${RECORD}/status`]: { body: row({ version: 5, status: 'On Hold' }) },
      [`POST ${RECORD}/archive`]: { body: row({ version: 5, archived_at: '2026-01-01T00:00:00Z' }) },
      [`POST ${RECORD}/restore`]: { body: row({ version: 6 }) },
      'GET /beneficiaries?search=KH-2002&limit=100': listOf(row({ id: 'dup', kh_code: 'KH-2002' })),
      'POST /beneficiaries/dup/merge-requests': { status: 201, body: {} },
    })
    await changeBeneficiaryStatus(record, { status: 'On Hold', date: '2026-01-01', reason: 'Family request' }, { idempotencyKey: 'key-status' })
    await archiveBeneficiary(ID, 4, 'Left the programme', { idempotencyKey: 'key-archive' })
    await restoreBeneficiary(ID, 5, { idempotencyKey: 'key-restore' })
    await requestServerMerge(record, 'KH-2002', 'Same person', 'key-merge')
    expect(sent.filter((r) => r.method === 'POST').map((r) => r.key)).toEqual(['key-status', 'key-archive', 'key-restore', 'key-merge'])
  })

  it.each([
    [409, 'conflict', 'Both records have a transcript for 2024 Semester 1. Return one of them first.'],
    [403, 'permission_denied', 'The duplicate has a linked account that you may not move.'],
  ])('shows why a merge was refused (%i)', async (status, code, message) => {
    const { record } = await opened({
      'GET /beneficiaries?search=KH-2002&limit=100': listOf(row({ id: 'dup', kh_code: 'KH-2002' })),
      'POST /beneficiaries/dup/merge-requests': refusal(status, code, message),
    })
    await expect(requestServerMerge(record, 'KH-2002', 'Same person')).rejects.toThrow(message)
  })
})

describe('reading beneficiaries from the server', () => {
  it('asks for graduates only when staff preview the portal', async () => {
    const { sent } = await opened({ 'GET /beneficiaries?stage=Graduate&limit=100': listOf(row({ stage: 'Graduate' })) })
    await expect(fetchServerGraduates()).resolves.toMatchObject([{ id: ID, stage: 'Graduate' }])
    expect(sent.map((r) => r.path)).toEqual(['/beneficiaries?stage=Graduate&limit=100'])
  })

  it('builds the timeline from the status history alone, the last recorded first', async () => {
    const { record, sent } = await opened({
      [`GET ${RECORD}/status?limit=100`]: listOf(
        { id: 'c2', effective_on: '2024-12-20', from_status: 'On Hold', to_status: 'Inactive', changed_by_name: 'Sam Staff', note: '', created_at: '2025-03-01T22:00:00Z' },
        { id: 'c1', effective_on: '2025-01-01', from_status: 'Active', to_status: 'On Hold', changed_by_name: 'Sam Staff', note: '', created_at: '2025-01-01T08:00:00Z' },
      ),
    })
    await expect(fetchBeneficiaryTimeline(record)).resolves.toMatchObject([
      { id: 'c2', date: '2024-12-20', change: { recordedAt: '2025-03-01T22:00:00Z' } },
      { id: 'c1', date: '2025-01-01', change: { recordedAt: '2025-01-01T08:00:00Z' } },
    ])
    expect(sent.map((r) => r.path)).toEqual([`${RECORD}/status?limit=100`])
  })

  it('stops reading with the screen that asked', async () => {
    const { record } = await opened({})
    const signal = AbortSignal.abort()
    const query = { search: '', stage: 'all', status: 'all', school: 'all', archived: false, page: 1, pageSize: 10 } as const
    const reads = [() => fetchBeneficiary(ID, signal), () => fetchBeneficiaries(query, signal), () => fetchBeneficiaryTimeline(record, signal), () => fetchServerGraduates(signal)]
    for (const read of reads) await expect(read()).rejects.toThrow(/abort/i)
  })
})
