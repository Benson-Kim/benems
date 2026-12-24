import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import type { FamilyMember, FamilyNoteEntry } from './familyTypes'
import type { AcademicRecord, Observation } from './educationTypes'
import { listOf, stubServer, type Reply } from './testServer'
import { stubMemoryStorage } from './testStorage'

vi.mock('./apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const ID = '6f1c0a52-0000-4000-8000-000000000001'
const SCHOOL = '6f1c0a52-0000-4000-8000-0000000000aa'
const beneficiary = (over: object = {}) => ({
  id: ID,
  kh_code: 'KH-1001',
  full_name: 'Amina Test',
  stage: 'Secondary',
  status: 'Active',
  school_id: SCHOOL,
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
const school = { id: SCHOOL, code: 'HIL', name: 'Hilltop School', category: 'Boarding', county: 'Meru', archived_at: null }
const refusal = (status: number, code: string, message: string): Reply => ({ status, body: { status, error: { code, message } } })
const stale = refusal(412, 'precondition_failed', 'Changed.')

const member = (over: object = {}) => ({
  id: 'm1',
  version: 2,
  full_name: 'Rose Parent',
  relationship: 'Mother',
  is_primary_contact: true,
  phone: '',
  email: '',
  occupation: 'Farmer',
  date_of_birth: null,
  gender: '',
  marital_status: '',
  employment_status: '',
  education_level: '',
  monthly_income: '',
  id_number: '',
  notes: '',
  archived_at: null,
  archive_reason: '',
  created_at: '2025-03-01T09:00:00Z',
  ...over,
})

const term = (over: object = {}) => ({
  id: 'r2',
  version: 2,
  academic_year: '2025',
  term: 'Term 1',
  level: 'Form 2',
  recorded_on: '2025-04-01',
  subjects_recorded: 8,
  average_grade: 'B',
  grade_label: 'Very Good',
  grade_points: null,
  position: null,
  total_in_class: null,
  notes: '',
  is_withdrawn: false,
  change_reason: 'Wrong grade',
  recorded_by_name: 'Sam Staff',
  created_at: '2025-04-02T09:00:00Z',
  ...over,
})

const observation = (over: object = {}) => ({
  id: 'o1',
  version: 1,
  academic_year: '2025',
  term: 'Term 1',
  tone: 'positive',
  title: 'Improved',
  description: '',
  category: '',
  subject: '',
  audience: 'staff',
  observed_on: '2025-04-03',
  author_id: 'account-1',
  author_name: 'Sam Staff',
  created_at: '2025-04-03T09:00:00Z',
  ...over,
})

const FAMILY = `/beneficiaries/${ID}/family`
const NOTES = `/beneficiaries/${ID}/notes`
const RECORDS = `/education/${ID}/records`
const OBSERVATIONS = `/beneficiaries/${ID}/observations`

const answers = () => ({
  [`GET /beneficiaries/${ID}`]: { body: beneficiary() } as Reply,
  [`GET ${FAMILY}?limit=100`]: listOf(member()),
  [`GET ${FAMILY}?archived=true&limit=100`]: listOf(member({ id: 'm2', full_name: 'Old Uncle', relationship: 'Uncle', is_primary_contact: false, archived_at: '2025-05-01T09:00:00Z', archive_reason: 'Moved away' })),
  [`GET ${NOTES}?limit=100`]: listOf({ id: 'n1', version: 1, member_id: null, body: 'Visited', audience: 'all_staff', noted_on: '2025-04-01', author_id: 'account-2', author_name: 'Sam Staff' }),
  [`GET ${RECORDS}?limit=100`]: listOf(term()),
  [`GET ${OBSERVATIONS}?limit=100`]: listOf(observation(), observation({ id: 'o2', academic_year: null, term: null })),
  'GET /schools?limit=100': listOf(school),
})

async function signIn(role: string, scope: { kind: 'ORGANIZATION' }[] = [{ kind: 'ORGANIZATION' }]) {
  const { signInSession } = await import('./session')
  signInSession({ role, scope, memberId: 'member-1', accountId: 'account-1', name: 'Sam Staff', initials: 'SS' })
}

async function openRecord() {
  const { beneficiaryStore } = await import('./beneficiaryList')
  await beneficiaryStore.refreshOne(ID)
}

// The first load of these modules can outlast the time limit of a single test
beforeAll(async () => {
  await import('@/features/beneficiaries/familyRecords')
  await import('@/features/education/educationRecords')
}, 60_000)

beforeEach(async () => {
  vi.resetModules()
  stubMemoryStorage()
  await signIn('Records steward')
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('family on the server', () => {
  it('shows current and past members, the primary contact and the notes', async () => {
    stubServer(answers())
    await openRecord()
    const { loadFamily } = await import('@/features/beneficiaries/familyRecords')
    const { getFamilyState } = await import('./familyStore')
    await loadFamily(ID)
    const state = getFamilyState(ID)
    expect(state.primaryContact).toBe('Rose Parent (Mother)')
    expect(state.members.map((m) => [m.name, m.status, m.deactivationReason])).toEqual([
      ['Rose Parent', 'Active', undefined],
      ['Old Uncle', 'Inactive', 'Moved away'],
    ])
    expect(state.notes[0]).toMatchObject({ text: 'Visited', visibility: 'Visible to All Staff', author: 'Sam Staff' })
  })

  it('sends the version the form was filled from, and says when it is out of date', async () => {
    const sent = stubServer({ ...answers(), [`PATCH ${FAMILY}/m1`]: stale })
    await openRecord()
    const { loadFamily, saveFamilyMember } = await import('@/features/beneficiaries/familyRecords')
    const { getFamilyState } = await import('./familyStore')
    await loadFamily(ID)
    const opened: FamilyMember = { ...getFamilyState(ID).members[0], version: 1 }
    await expect(saveFamilyMember(ID, { ...opened, notes: 'Works nights' }, opened, 'k'.repeat(20))).rejects.toThrow(/Someone else changed this record/)
    const patch = sent.find((r) => r.method === 'PATCH')
    // Only what was edited, so nothing the form cannot show is rewritten
    expect(patch).toMatchObject({ ifMatch: '"1"', key: 'k'.repeat(20), body: { notes: 'Works nights' } })
    expect(patch?.body).toEqual({ notes: 'Works nights' })
    expect(sent.at(-1)?.method).toBe('GET')
  })

  it('sends nothing when a member is saved unchanged', async () => {
    const sent = stubServer(answers())
    await openRecord()
    const { loadFamily, saveFamilyMember } = await import('@/features/beneficiaries/familyRecords')
    const { getFamilyState } = await import('./familyStore')
    await loadFamily(ID)
    const opened = getFamilyState(ID).members[0]
    await saveFamilyMember(ID, { ...opened }, opened)
    expect(sent.filter((r) => r.method !== 'GET')).toEqual([])
  })

  it('drops the rows of a load that a later one has overtaken', async () => {
    const { beginLoad } = await import('./serverRecords')
    const [older, newer, elsewhere] = [beginLoad('a'), beginLoad('a'), beginLoad('b')]
    expect(newer()).toBe(true)
    expect(older()).toBe(false)
    expect(elsewhere()).toBe(true)
    // A later load that failed never reports in, so an earlier one may still be shown
    const first = beginLoad('a')
    beginLoad('a')
    expect(first()).toBe(true)
  })

  it('keeps a note as narrow as its writer chose', async () => {
    const sent = stubServer({ ...answers(), [`POST ${NOTES}`]: { status: 201, body: {} } })
    await openRecord()
    const { saveFamilyNote } = await import('@/features/beneficiaries/familyRecords')
    const note: FamilyNoteEntry = { id: 'x', text: 'Quiet word', author: 'Sam Staff', timestamp: '' }
    await saveFamilyNote(ID, { ...note, visibility: 'Visible to School Staff' })
    await saveFamilyNote(ID, { ...note, visibility: 'Something new' })
    expect(sent.filter((r) => r.method === 'POST').map((r) => (r.body as { audience: string }).audience)).toEqual(['school_staff', 'private'])
  })

  it('does not report a saved change as failed when only the reload fails', async () => {
    const table: Record<string, Reply> = { ...answers(), [`POST ${FAMILY}/m1/primary-contact`]: { body: member() } }
    stubServer(table)
    await openRecord()
    const { choosePrimaryContact, loadFamily } = await import('@/features/beneficiaries/familyRecords')
    const { getFamilyState } = await import('./familyStore')
    await loadFamily(ID)
    const first = getFamilyState(ID).members[0]
    table[`GET ${NOTES}?limit=100`] = { status: 503 }
    await expect(choosePrimaryContact(ID, first)).resolves.toBeUndefined()
  })

  it('sends nothing for a role that may not change the family', async () => {
    const sent = stubServer(answers())
    await signIn('School liaison')
    const { can } = await import('./permissions')
    const { signedInUser } = await import('./session')
    await openRecord()
    const { beneficiaryContext } = await import('./beneficiaryProfileStore')
    expect(can(signedInUser, 'beneficiary.edit', beneficiaryContext(ID))).toBe(false)
    const { saveFamilyMember } = await import('@/features/beneficiaries/familyRecords')
    await expect(saveFamilyMember(ID, { id: 'm1', name: 'A', initials: 'A', relationship: 'Aunt' }, null)).rejects.toThrow()
    expect(sent.filter((r) => r.method !== 'GET')).toEqual([])
  })
})

describe('education on the server', () => {
  it('shows results that are not known yet as unknown, and keeps observations with their term', async () => {
    stubServer(answers())
    await openRecord()
    const { loadEducation } = await import('@/features/education/educationRecords')
    const { listAcademicRecords, listObservations } = await import('./educationStore')
    const { gradePointsText, positionText } = await import('./educationTypes')
    await loadEducation(ID)
    const [record] = listAcademicRecords(ID)
    expect([gradePointsText(record), positionText(record)]).toEqual(['—', '—'])
    // Recorded against the version this one corrected
    expect(listObservations('r2', ID).map((o) => o.id)).toEqual(['o1'])
  })

  it('reloads when the server says the term was corrected meanwhile, and keeps its words', async () => {
    const newer = 'This record has a newer version. Reload it before changing it.'
    const table: Record<string, Reply> = { ...answers(), [`POST ${RECORDS}/r2/correct`]: refusal(409, 'conflict', newer) }
    stubServer(table)
    await openRecord()
    const { currentRecordId, loadEducation, saveAcademicRecord } = await import('@/features/education/educationRecords')
    const { listAcademicRecords } = await import('./educationStore')
    await loadEducation(ID)
    const [opened] = listAcademicRecords(ID)
    table[`GET ${RECORDS}?limit=100`] = listOf(term({ id: 'r3', version: 3 }))
    await expect(saveAcademicRecord(ID, opened, { replaces: opened, reason: 'Wrong grade' })).rejects.toThrow(newer)
    expect(listAcademicRecords(ID).map((r) => r.id)).toEqual(['r3'])
    // A page still holding the old id finds the term under its new one
    expect(currentRecordId(ID, opened)).toBe('r3')
  })

  it('corrects a term with a reason and opens the new version', async () => {
    const sent = stubServer({ ...answers(), [`POST ${RECORDS}/r2/correct`]: { status: 201, body: term({ id: 'r3', version: 3 }) } })
    await openRecord()
    const { loadEducation, saveAcademicRecord } = await import('@/features/education/educationRecords')
    const { listAcademicRecords } = await import('./educationStore')
    await loadEducation(ID)
    const record: AcademicRecord = listAcademicRecords(ID)[0]
    await expect(saveAcademicRecord(ID, { ...record, averageGrade: 'A' }, { replaces: record, reason: 'Regraded' })).resolves.toBe('r3')
    const request = sent.find((r) => r.method === 'POST')
    expect(request?.ifMatch).toBe('"2"')
    expect(request?.body).toMatchObject({ average_grade: 'A', reason: 'Regraded', grade_points: null, position: null, recorded_on: '2025-04-01' })
    expect(request?.body).not.toHaveProperty('term')
  })

  it('never shares an observation with a guardian unless the writer chose that', async () => {
    const sent = stubServer({ ...answers(), [`POST ${OBSERVATIONS}`]: { status: 201, body: observation() } })
    await openRecord()
    const { saveObservation } = await import('@/features/education/educationRecords')
    const draft: Observation = { id: 'x', type: 'neutral', status: 'Neutral', title: 'Seen', description: 'Quiet', author: '', date: '03 Apr 2025', time: '' }
    await saveObservation(ID, 'r2', draft)
    await saveObservation(ID, 'r2', { ...draft, visibility: 'Visible to Guardian' })
    expect(sent.filter((r) => r.method === 'POST').map((r) => (r.body as { audience: string }).audience)).toEqual(['staff', 'guardian'])
  })

  it('withdraws a term with its reason instead of deleting it', async () => {
    const sent = stubServer({ ...answers(), [`POST ${RECORDS}/r2/withdraw`]: { status: 201, body: term({ is_withdrawn: true }) } })
    await openRecord()
    const { loadEducation, removeAcademicRecord } = await import('@/features/education/educationRecords')
    const { listAcademicRecords } = await import('./educationStore')
    await loadEducation(ID)
    await removeAcademicRecord(ID, listAcademicRecords(ID)[0], 'Entered for the wrong person')
    expect(sent.find((r) => r.method === 'POST')).toMatchObject({ ifMatch: '"2"', body: { reason: 'Entered for the wrong person' } })
    expect(sent.some((r) => r.method === 'DELETE')).toBe(false)
  })
})

describe('beneficiaries on the server', () => {
  it('shows the code people know, not the internal id', async () => {
    stubServer(answers())
    await openRecord()
    const { resolveBeneficiaryHeader } = await import('./beneficiaryProfileStore')
    expect(resolveBeneficiaryHeader(ID)?.id).toBe('KH-1001')
  })

  it('pages with the cursor and says when more follow', async () => {
    const list = '/beneficiaries?archived=false&limit=2'
    const sent = stubServer({
      ...answers(),
      [`GET ${list}`]: { body: { items: [beneficiary(), beneficiary({ id: 'b2' })], next_cursor: 'next' } },
      [`GET ${list}&cursor=next`]: listOf(beneficiary({ id: 'b3' })),
    })
    const { fetchServerBeneficiaries } = await import('@/features/beneficiaries/serverBeneficiaries')
    const query = { search: '', stage: 'all', status: 'all', school: 'all', archived: false, page: 1, pageSize: 2 } as never as Parameters<typeof fetchServerBeneficiaries>[0]
    await expect(fetchServerBeneficiaries(query)).resolves.toMatchObject({ total: 3, more: true })
    await expect(fetchServerBeneficiaries({ ...query, page: 2 })).resolves.toMatchObject({ total: 3, more: false, rows: [{ id: 'b3' }] })
    expect(sent).toHaveLength(2)
  })

  it('says which half was saved when the status is refused after the details', async () => {
    stubServer({
      ...answers(),
      [`PATCH /beneficiaries/${ID}`]: { body: beneficiary({ version: 5, level: 'Form 3' }) },
      [`POST /beneficiaries/${ID}/status`]: refusal(409, 'conflict', 'That status is not allowed.'),
    })
    const { serverBeneficiaryStore } = await import('@/features/beneficiaries/serverBeneficiaries')
    await expect(serverBeneficiaryStore.update(ID, 4, { level: 'Form 3', status: 'On Hold' })).rejects.toThrow(
      /other details were saved, but the status was not\. That status is not allowed\./,
    )
  })

  it('asks for a merge with both versions and refuses a code that is not open to the person', async () => {
    const sent = stubServer({
      ...answers(),
      'GET /beneficiaries?search=KH-2002&limit=100': listOf(beneficiary({ id: 'dup', kh_code: 'KH-2002', version: 7 })),
      'GET /beneficiaries?search=KH-9999&limit=100': listOf(),
      'POST /beneficiaries/dup/merge-requests': { status: 201, body: {} },
    })
    const { requestServerMerge, toSummary } = await import('@/features/beneficiaries/serverBeneficiaries')
    const target = toSummary(beneficiary() as never)
    await requestServerMerge(target, ' kh-2002 ', 'Same person')
    expect(sent.at(-1)?.body).toEqual({ target_id: ID, source_version: 7, target_version: 4, reason: 'Same person' })
    await expect(requestServerMerge(target, 'KH-9999', 'x')).rejects.toThrow(/No current record with the code KH-9999/)
  })
})

describe('keys and full histories', () => {
  it('sends the key of each family and education change', async () => {
    const sent = stubServer(answers())
    await openRecord()
    const family = await import('@/features/beneficiaries/familyRecords')
    const education = await import('@/features/education/educationRecords')
    const person = { id: 'm1', version: 2, name: 'Rose Parent' } as FamilyMember
    const writes = [
      () => family.deactivateMember(ID, person, 'Moved away', undefined, 'key-1'),
      () => family.reactivateMember(ID, person, 'key-2'),
      () => family.choosePrimaryContact(ID, person, 'key-3'),
      () => family.removeFamilyNote(ID, { id: 'n1', version: 1 } as FamilyNoteEntry, 'Wrong record', 'key-4'),
      () => education.removeAcademicRecord(ID, { id: 'r2', version: 2 } as AcademicRecord, 'Wrong record', 'key-5'),
      () => education.removeObservation(ID, 'r2', { id: 'o1', version: 1 } as Observation, 'Wrong record', 'key-6'),
    ]
    for (const write of writes) await write().catch(() => undefined)
    expect(sent.filter((r) => r.method !== 'GET').map((r) => r.key)).toEqual(['key-1', 'key-2', 'key-3', 'key-4', 'key-5', 'key-6'])
  })

  it('reads every page of a term history', async () => {
    const versions = `GET ${RECORDS}/r2/versions?limit=100`
    stubServer({
      ...answers(),
      [versions]: { body: { items: [term()], next_cursor: 'next' } },
      [`GET ${RECORDS}/r2/versions?limit=100&cursor=next`]: listOf(term({ id: 'r1', version: 1 })),
    })
    const { fetchRecordHistory } = await import('@/features/education/educationRecords')
    await expect(fetchRecordHistory(ID, 'r2')).resolves.toHaveLength(2)
  })

  it('stops loading records with the screen that asked', async () => {
    stubServer(answers())
    await openRecord()
    const { loadFamily } = await import('@/features/beneficiaries/familyRecords')
    const { fetchRecordHistory, loadEducation } = await import('@/features/education/educationRecords')
    const { fetchServerSurveys, fetchServerTranscripts } = await import('@/features/portal/serverPortal')
    const signal = AbortSignal.abort()
    const reads = [() => loadFamily(ID, signal), () => loadEducation(ID, signal), () => fetchRecordHistory(ID, 'r2', signal), () => fetchServerSurveys(ID, signal), () => fetchServerTranscripts(ID, signal)]
    for (const read of reads) await expect(read()).rejects.toThrow(/abort/i)
  })
})

describe('a graduate on the server', () => {
  const own = { id: ID, kh_code: 'KH-1001', full_name: 'Amina Test', stage: 'Graduate', school_name: 'Hilltop School', level: 'Year 1', county: 'Meru' }

  beforeEach(() => signIn('Graduate', []))

  it('reads only the record and rows the server links to the account', async () => {
    const sent = stubServer({ 'GET /me/beneficiary': { body: own }, 'GET /me/surveys?limit=100': listOf(), 'GET /me/transcripts?limit=100': listOf() })
    const { serverBeneficiaryStore } = await import('@/features/beneficiaries/serverBeneficiaries')
    const { fetchServerSurveys, fetchServerTranscripts } = await import('@/features/portal/serverPortal')
    await expect(serverBeneficiaryStore.list()).resolves.toMatchObject([{ id: ID, caseOwner: '' }])
    await expect(serverBeneficiaryStore.get('someone-else')).resolves.toBeNull()
    await Promise.all([fetchServerSurveys(ID), fetchServerTranscripts(ID)])
    expect(sent.every((r) => r.path.startsWith('/me/'))).toBe(true)
  })

  it('writes in their own mailbox without naming a beneficiary', async () => {
    const sent = stubServer({ 'POST /me/threads': { status: 201, body: {} } })
    const { startThread } = await import('@/features/messages/serverThreads')
    await startThread({ kind: 'own' }, { subject: ' Fees ', body: ' Hello ', beneficiaryId: 'someone-else' }, 'k'.repeat(20))
    expect(sent[0]).toMatchObject({ key: 'k'.repeat(20), body: { subject: 'Fees', body: 'Hello' } })
    expect(sent[0].body).not.toHaveProperty('beneficiary_id')
  })

  it('knows a started conversation as read and current', async () => {
    stubServer({ 'POST /me/threads': { status: 201, body: { id: 't1', subject: 'Fees', is_unread: false, archived_at: null } } })
    const { startThread } = await import('@/features/messages/serverThreads')
    await expect(startThread({ kind: 'own' }, { subject: 'Fees', body: 'Hello', beneficiaryId: '' }, 'key-start')).resolves.toMatchObject({ is_unread: false, archived_at: null })
  })

  it('sends survey answers and inbox changes under the key it was given', async () => {
    const sent = stubServer({ 'PATCH /me/threads/t1': { body: {} } })
    const { changeInbox } = await import('@/features/messages/serverThreads')
    const { submitServerSurvey } = await import('@/features/portal/serverPortal')
    await changeInbox('t1', { archived: true }, 'key-inbox')
    await submitServerSurvey('s1', 3, { q1: 'Well' }, 'key-survey').catch(() => undefined)
    expect(sent.map((r) => r.key)).toEqual(['key-inbox', 'key-survey'])
  })

  it('forgets the linked record when the session ends', async () => {
    stubServer({ 'GET /me/beneficiary': { body: own } })
    const { serverBeneficiaryStore } = await import('@/features/beneficiaries/serverBeneficiaries')
    const { ownGraduateIdOf } = await import('@/features/portal/ownGraduate')
    await serverBeneficiaryStore.list()
    expect(ownGraduateIdOf('member-1')).toBe(ID)
    await import('./queryClient')
    const { signOutSession } = await import('./session')
    signOutSession()
    expect(ownGraduateIdOf('member-1')).toBe('')
  })
})

describe('refusals from the server', () => {
  it.each([
    [403, 'permission_denied', 'Your access ended.', /Your access ended/],
    [404, 'not_found', 'Not found.', /not|no longer/i],
    [409, 'conflict', 'This term is already recorded.', /already recorded/],
    [428, 'precondition_required', 'x', /missing the latest version/],
  ])('explains %i in words', async (status, code, message, words) => {
    const { serverRequest } = await import('./apiClient')
    const { UserFacingError } = await import('./errors')
    stubServer({ 'POST /thing': refusal(status, code, message) })
    const err = await serverRequest('/thing', { method: 'POST', body: {} }).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(UserFacingError)
    expect((err as Error).message).toMatch(words)
  })

  it('drops rows that arrive after the person signed out', async () => {
    const { serverRequest } = await import('./apiClient')
    const { signOutSession } = await import('./session')
    stubServer({
      'GET /thing': () => {
        signOutSession()
        return { body: { secret: true } }
      },
    })
    await expect(serverRequest('/thing')).rejects.toThrow(/signed out/)
  })
})
