import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { StepUpRequiredError } from '@/lib/errors'
import { signInSession, signOutSession } from '@/lib/session'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import {
  APPROVAL_CATEGORIES,
  APPROVAL_OUTCOMES,
  ATTENDANCES,
  EVENT_PHASES,
  EVENT_TYPES,
  gateLabels,
  LOGISTICS_CATEGORIES,
  LOGISTICS_STATES,
  PHASE_COMMANDS,
  PRIMARY_GROUPS,
  RSVPS,
  SCHOOL_CONFIRMATIONS,
  VOLUNTEER_ROLES,
} from '../model/enums'
import { aBooking, aCount, aDay, aMission, anAttendance, anEvent, anItem, aPack, aSession, aVisit } from '../testRecords'
import { createMissionsApi, PAGE_SIZE } from './missionsApi'
import type { Participation, PlanDecision, ScheduleChange } from './types'

const BASE = 'https://app.test/api/v1'
const ID = '11111111-2222-4333-8444-555555555555'
const PART = '99999999-2222-4333-8444-555555555555'
const api = createMissionsApi(BASE)

interface Parameter {
  name?: string
  'in'?: string
  $ref?: string
}
interface Schema {
  $ref?: string
  properties?: Record<string, Schema>
  anyOf?: Schema[]
  oneOf?: Schema[]
  items?: Schema
  enum?: string[]
}
interface Operation {
  parameters?: Parameter[]
  requestBody?: { content: Record<string, { schema: Schema }> }
  responses?: Record<string, { content?: Record<string, { schema: Schema }> }>
}
interface Contract {
  paths: Record<string, Record<string, Operation>>
  components: { schemas: Record<string, Schema>; parameters?: Record<string, Parameter> }
}
const documents = import.meta.glob<string>('../../../../../api/openapi/benems.openapi.json', { query: '?raw', import: 'default', eager: true })
const contract = JSON.parse(Object.values(documents)[0] ?? '{}') as Contract

/** The published operation a request goes to. Fixed parts of a path win over parts that vary. */
function operationOf(method: string, path: string) {
  const at = `/api/v1${path}`.split('/')
  const [match] = Object.entries(contract.paths)
    .filter(([template, item]) => {
      const parts = template.replace(/\/$/, '').split('/')
      return method.toLowerCase() in item && parts.length === at.length && parts.every((part, index) => part.startsWith('{') || part === at[index])
    })
    .sort(([a], [b]) => a.split('{').length - b.split('{').length)
  if (!match) throw new Error(`The contract has no ${method} ${path}`)
  const operation = match[1][method.toLowerCase()]
  const named = (where: string) => (operation.parameters ?? []).map((one) => (one.$ref ? contract.components.parameters?.[one.$ref.split('/').pop() ?? ''] : one)).flatMap((one) => (one?.in === where && one.name ? [one.name] : []))
  const answer = Object.entries(operation.responses ?? {}).find(([status]) => status.startsWith('2'))?.[1].content?.['application/json']?.schema
  return { answer, query: named('query'), headers: named('header').map((name) => name.toLowerCase()), schema: operation.requestBody?.content['application/json']?.schema }
}

const fieldsOf = (schema: Schema | undefined): string[] => {
  if (!schema) return []
  if (schema.$ref) return fieldsOf(contract.components.schemas[schema.$ref.split('/').pop() ?? ''])
  return [...Object.keys(schema.properties ?? {}), ...[...(schema.anyOf ?? []), ...(schema.oneOf ?? [])].flatMap(fieldsOf)]
}

const resolved = (schema: Schema | undefined): Schema => (schema?.$ref ? resolved(contract.components.schemas[schema.$ref.split('/').pop() ?? '']) : (schema ?? {}))
/** The names a response holds, or those of one row of the list called `within`. */
const answerFields = (schema: Schema | undefined, within?: string) =>
  Object.keys((within ? resolved(resolved(schema).properties?.[within]?.items) : resolved(schema)).properties ?? {}).sort()

function stubFetch(status = 200, body: unknown = {}, type = 'application/json') {
  const calls: { path: string; query: URLSearchParams; init: RequestInit }[] = []
  vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    const { pathname, searchParams } = new URL(String(url))
    calls.push({ path: pathname.replace('/api/v1', ''), query: searchParams, init: init ?? {} })
    return new Response(typeof body === 'string' ? body : JSON.stringify(body), { status, headers: { 'Content-Type': type } })
  })
  return calls
}

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
})
afterEach(() => {
  signOutSession()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const change = { key: 'intent-1', version: 3 }
const write = { key: 'intent-1' }
const event = { title: 'T', edition: '', owner_id: null, starts_on: null, ends_on: null, local_time: null, time_zone: 'Africa/Nairobi', venue: '' }
const trip = { title: 'T', cycle_label: 'C', owner_id: null, us_liaison_id: null, kenya_coordinator_id: null, starts_on: null, ends_on: null, venue: '' }
const visit = { title: 'T', contact_member_id: null, local_time: null, venue: '', planned_count: 1 }
const session = { title: 'S', objective: '', start_time: null, end_time: null, owner_id: null }
const item = { category: 'OTHER' as const, label: 'L', required_quantity: 1, unit: '', responsible_id: null }
const count = { planned_count: 1, custodian_id: null, roster_reference: '' }
const row = { id: PART, event_id: ID }

const changes: [string, () => Promise<unknown>][] = [
  ['updateEvent', () => api.updateEvent(ID, { ...event, actual_date: null, outcome: '' }, change)],
  ['moveEvent', () => api.moveEvent(ID, 'CONFIRM', change)],
  ['archiveEvent', () => api.archiveEvent(ID, 'Over', change)],
  ['restoreEvent', () => api.restoreEvent(ID, change)],
  ['updateParticipant', () => api.updateParticipant(row, { group: 'US_BOARD', rsvp: 'INVITED', attendance: 'ATTENDED' }, change)],
  ['confirmVolunteer', () => api.confirmVolunteer(ID, change)],
  ['releaseVolunteer', () => api.releaseVolunteer(ID, change)],
  ['updateLogistics', () => api.updateLogistics(row, { ...item, confirmed_quantity: 1, state: 'CONFIRMED' }, change)],
  ['updateMission', () => api.updateMission(ID, { ...trip, outcome: '' }, change)],
  ['reschedule by days', () => api.reschedule(ID, { shift_days: 2 }, change)],
  ['reschedule parts', () => api.reschedule(ID, { changes: [{ kind: 'RETREAT_DAY', id: PART, version: 1, local_date: null }] }, change)],
  ['decidePlan', () => api.decidePlan(ID, { category: 'OPERATIONS', outcome: 'APPROVED' }, change)],
  ['createVisit', () => api.createVisit(ID, { ...visit, school_id: PART, visit_date: null }, change)],
  ['updateVisit', () => api.updateVisit(ID, { ...visit, starts_on: null, ends_on: null, confirmation: 'PENDING', confirmation_reference: '', actual_count: 1 }, change)],
  ['createRetreat', () => api.createRetreat(ID, { title: 'R', first_date: null, venue: '', owner_id: null }, change)],
  ['updateDay', () => api.updateDay(ID, { venue: '', state: 'PLANNED' }, change)],
  ['updateSession', () => api.updateSession(ID, { ...session, state: 'CANCELLED' }, change)],
  ['updateCount', () => api.updateCount({ id: PART, day_id: ID }, { ...count, actual_count: 1 }, change)],
]

const additions: [string, () => Promise<unknown>][] = [
  ['createEvent', () => api.createEvent({ ...event, type: 'GND', parent_event_id: null }, write)],
  ['addParticipant', () => api.addParticipant(ID, { member_id: PART, group: 'US_BOARD', rsvp: 'INVITED' }, write)],
  [
    'proposeVolunteer',
    () =>
      api.proposeVolunteer(
        ID,
        { member_id: PART, role: 'DRIVER', exclusive: true, day_id: null, session_id: null, starts_at: null, ends_at: null, buffer_before: 0, buffer_after: 0 },
        write,
      ),
  ],
  ['addLogistics', () => api.addLogistics(ID, item, write)],
  ['createMission', () => api.createMission({ ...trip, occurrence_code: 'MT-2028', cycle_year: 2028 }, write)],
  ['preparePack', () => api.preparePack(ID, 'For the drivers', write)],
  ['withdrawPack', () => api.withdrawPack(row, write)],
  ['createSession', () => api.createSession(ID, session, write)],
  ['recordAttendance', () => api.recordAttendance(ID, [{ participation_id: PART, attendance: 'ATTENDED', version: null }], write)],
  ['addCount', () => api.addCount(ID, { ...count, school_id: PART }, write)],
]

const header = (init: RequestInit, name: string) => new Headers(init.headers).get(name)
const bodyOf = (init: RequestInit) => (init.body ? (JSON.parse(String(init.body)) as object) : {})

describe('every change matches the published contract', () => {
  it.each(changes)('%s names the version it was made against', async (_name, send) => {
    const calls = stubFetch()
    await send()
    const [{ path, init }] = calls
    const { headers, schema } = operationOf(String(init.method), path)
    expect(headers).toContain('if-match')
    expect(header(init, 'If-Match')).toBe('"3"')
    expect(header(init, 'Idempotency-Key')).toBe('intent-1')
    expect(fieldsOf(schema)).toEqual(expect.arrayContaining(Object.keys(bodyOf(init))))
  })

  it.each(additions)('%s carries one key and no version', async (_name, send) => {
    const calls = stubFetch()
    await send()
    const [{ path, init }] = calls
    const { headers, schema } = operationOf(String(init.method), path)
    expect(headers).not.toContain('if-match')
    expect(header(init, 'If-Match')).toBeNull()
    expect(header(init, 'Idempotency-Key')).toBe('intent-1')
    expect(fieldsOf(schema)).toEqual(expect.arrayContaining(Object.keys(bodyOf(init))))
  })
})

describe('every read', () => {
  const eventQuery = { search: ' trip ', type: 'GND' as const, phase: 'DRAFT' as const, archived: true, parent: ID }
  const lists: [string, (signal: AbortSignal) => Promise<unknown>][] = [
    ['events', (signal) => api.listEvents(eventQuery, 'next', signal)],
    ['mission trips', (signal) => api.listMissions({ search: 'x', phase: 'DRAFT', archived: false }, 'next', signal)],
    ['participants', (signal) => api.listParticipants(ID, 'next', signal)],
    ['volunteers', (signal) => api.listAssignments(ID, PART, 'next', signal)],
    ['logistics', (signal) => api.listLogistics(ID, 'next', signal)],
    ['schedule changes', (signal) => api.listScheduleChanges(ID, 'next', signal)],
    ['decisions', (signal) => api.listDecisions(ID, 'next', signal)],
    ['packs', (signal) => api.listPacks(ID, 'next', signal)],
    ['visits', (signal) => api.listVisits(ID, 'next', signal)],
    ['attendance', (signal) => api.listAttendance(ID, 'next', signal)],
    ['school counts', (signal) => api.listCounts(ID, 'next', signal)],
  ]
  it.each(lists)('asks for one page of %s and can be stopped', async (_name, load) => {
    const calls = stubFetch(200, { items: [], next_cursor: null })
    await load(new AbortController().signal)
    const [{ path, query, init }] = calls
    expect(operationOf('GET', path).query).toEqual(expect.arrayContaining([...query.keys()]))
    expect(query.get('limit')).toBe(String(PAGE_SIZE))
    expect(query.get('cursor')).toBe('next')
    expect(init.signal).toBeInstanceOf(AbortSignal)
  })

  const records: [string, () => Promise<unknown>][] = [
    ['event', () => api.getEvent(ID)],
    ['mission trip', () => api.getMission(ID)],
    ['visit', () => api.getVisit(ID)],
    ['retreat days', () => api.listDays(ID)],
    ['retreat day', () => api.getDay(ID)],
    ['sessions', () => api.listSessions(ID)],
    ['session', () => api.getSession(ID)],
    ['schools', () => api.listSchools('kaaga')],
  ]
  it.each(records)('reads the %s from a published address', async (_name, load) => {
    const calls = stubFetch(200, { items: [] })
    await load()
    expect(() => operationOf('GET', calls[0].path)).not.toThrow()
  })
})

describe('an operations pack', () => {
  const refusal = (code: string, message = 'No.') => ({ status: 'error', error: { code, message } })

  it('is handed over as a spreadsheet file', async () => {
    const calls = stubFetch(200, 'part,name\r\n', 'text/csv; charset=utf-8')
    const file = await api.downloadPack(row)
    expect(file.type).toBe('text/csv;charset=utf-8')
    expect(await file.text()).toBe('part,name\r\n')
    expect(() => operationOf('GET', calls[0].path)).not.toThrow()
  })
  it('asks for the sign-in check when the server wants one', async () => {
    stubFetch(403, refusal('step_up_required'))
    await expect(api.downloadPack(row)).rejects.toBeInstanceOf(StepUpRequiredError)
  })
  it('of somebody else looks like none at all', async () => {
    stubFetch(404, refusal('not_found'))
    await expect(api.downloadPack(row)).rejects.toBeInstanceOf(NotFoundError)
  })
  it('that has expired says so in the server’s words', async () => {
    stubFetch(409, refusal('operations_pack_unavailable', 'This pack has expired.'))
    await expect(api.downloadPack(row)).rejects.toThrow('This pack has expired.')
  })
})

describe('refusals', () => {
  it('tell a stale version from a rule', async () => {
    stubFetch(412, { status: 'error', error: { code: 'precondition_failed', message: 'Changed.' } })
    await expect(api.confirmVolunteer(ID, change)).rejects.toBeInstanceOf(ConflictError)
    stubFetch(409, { status: 'error', error: { code: 'resource_conflict', message: 'They are not free at that time.' } })
    await expect(api.confirmVolunteer(ID, change)).rejects.toThrow('They are not free at that time.')
  })
})

describe('places given on their own', () => {
  it('leave out withdrawn grants and every other kind of access', async () => {
    const grant = { scope_type: 'RETREAT_DAY', scope_id: ID, scope_ref: 'Day 1', revoked_at: null }
    stubFetch(200, { grants: [grant, { ...grant, scope_id: PART, revoked_at: '2028-01-01T00:00:00Z' }, { ...grant, scope_type: 'EVENT' }] })
    await expect(api.listGrantedPlaces()).resolves.toEqual([{ kind: 'RETREAT_DAY', id: ID, name: 'Day 1' }])
  })
})

describe('what the screens expect back', () => {
  const participation: Participation = { id: 'p', version: 1, event_id: 'e', member_id: 'm', member_name: 'M', group: 'US_BOARD', rsvp: 'INVITED', attendance: 'ATTENDED' }
  const decision: PlanDecision = { id: 'd', category: 'OPERATIONS', outcome: 'APPROVED', programme_revision: 1, decided_by_id: null, decided_at: '' }
  const moved: ScheduleChange = { id: 'c', programme_revision: 1, subject_kind: 'EVENT', subject_id: 'e', field: 'PHASE', from_value: '', to_value: '', changed_by_id: null, changed_at: '' }
  const records: [string, () => Promise<unknown>, object][] = [
    ['an event', () => api.getEvent(ID), anEvent()],
    ['a mission trip', () => api.getMission(ID), aMission()],
    ['a visit', () => api.getVisit(ID), aVisit()],
    ['a retreat day', () => api.getDay(ID), aDay()],
    ['a session', () => api.getSession(ID), aSession()],
    ['a participant', () => api.addParticipant(ID, { member_id: PART, group: 'US_BOARD', rsvp: 'INVITED' }, write), participation],
    ['a logistics item', () => api.addLogistics(ID, item, write), anItem()],
    ['a school count', () => api.addCount(ID, { ...count, school_id: PART }, write), aCount()],
    ['a booking', () => api.confirmVolunteer(ID, change), aBooking()],
    ['a pack', () => api.withdrawPack(row, write), aPack()],
    ['a decision', () => api.decidePlan(ID, { category: 'OPERATIONS', outcome: 'APPROVED' }, change), decision],
  ]
  it.each(records)('of %s is exactly what the contract promises', async (_name, send, record) => {
    const calls = stubFetch()
    await send()
    const [{ path, init }] = calls
    expect(answerFields(operationOf(init.method ?? 'GET', path).answer)).toEqual(Object.keys(record).sort())
  })

  const aSummary = Object.fromEntries(Object.entries(aMission()).filter(([name]) => !['plan', 'can_reschedule', 'can_plan_counts', 'can_export'].includes(name)))
  const rows: [string, () => Promise<unknown>, object][] = [
    ['attendance', () => api.listAttendance(ID, null), anAttendance()],
    ['schedule changes', () => api.listScheduleChanges(ID, null), moved],
    ['mission trips', () => api.listMissions({ search: '', phase: '', archived: false }, null), aSummary],
  ]
  it.each(rows)('of a list of %s is exactly what the contract promises', async (_name, load, record) => {
    const calls = stubFetch()
    await load()
    expect(answerFields(operationOf('GET', calls[0].path).answer, 'items')).toEqual(Object.keys(record).sort())
  })
})

describe('the codes the screens know', () => {
  const codes: [string, string, readonly string[]][] = [
    ['EventResponse', 'type', EVENT_TYPES],
    ['EventResponse', 'phase', EVENT_PHASES],
    ['EventResponse', 'allowed_commands', PHASE_COMMANDS],
    ['ParticipantResponse', 'group', PRIMARY_GROUPS],
    ['ParticipantResponse', 'rsvp', RSVPS],
    ['ParticipantResponse', 'attendance', ATTENDANCES],
    ['VisitResponse', 'confirmation', SCHOOL_CONFIRMATIONS],
    ['AssignmentResponse', 'role', VOLUNTEER_ROLES],
    ['LogisticsResponse', 'category', LOGISTICS_CATEGORIES],
    ['LogisticsResponse', 'state', LOGISTICS_STATES],
    ['PlanDecision', 'category', APPROVAL_CATEGORIES],
    ['PlanDecision', 'outcome', APPROVAL_OUTCOMES],
    ['PlanResponse', 'unmet', Object.keys(gateLabels)],
  ]
  it.each(codes)('%s.%s are the ones the contract lists', (record, field, known) => {
    const published = contract.components.schemas[record].properties?.[field]
    expect([...known].sort()).toEqual([...(published?.enum ?? published?.items?.enum ?? [])].sort())
  })
})
