import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { OutdatedRecordError, SlowDownError, StepUpRequiredError } from '@/lib/errors'
import { signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { CAMPAIGN_MODES, CAMPAIGN_STATUSES, QUESTION_KINDS } from '../model/enums'
import { aCampaign, aChoice, aDefinition, anOwnSurvey } from '../testRecords'
import { createSurveysApi, PAGE_SIZE } from './surveysApi'
import type { Definition } from './types'

const BASE = 'https://app.test/api/v1'
const ID = '11111111-2222-4333-8444-555555555555'
const PART = '99999999-2222-4333-8444-555555555555'
const api = createSurveysApi(BASE)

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
  discriminator?: { mapping?: Record<string, string> }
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
const place = { scope_type: 'ORGANIZATION', scope_id: null }
const terms = { title: 'T', mode: 'anonymous' as const, min_k_anonymity: 5, closes_on: '2026-03-31' }

const changes: [string, () => Promise<unknown>][] = [
  ['renameBankItem', () => api.renameBankItem(ID, 'N', change)],
  ['rewordBankItem', () => api.rewordBankItem(ID, aChoice('q'), change)],
  ['archiveBankItem', () => api.archiveBankItem(ID, 'Over', change)],
  ['restoreBankItem', () => api.restoreBankItem(ID, change)],
  ['saveDraft', () => api.saveDraft(ID, aDefinition(), change)],
  ['discardDraft', () => api.discardDraft(ID, change)],
  ['publish', () => api.publish(ID, change)],
  ['retireVersion', () => api.retireVersion(ID, PART, change)],
  ['updateCampaign', () => api.updateCampaign(ID, terms, change)],
  ['deleteCampaign', () => api.deleteCampaign(ID, change)],
  ['openCampaign', () => api.openCampaign(ID, change)],
  ['closeCampaign', () => api.closeCampaign(ID, change)],
]

const additions: [string, () => Promise<unknown>][] = [
  ['createBankItem', () => api.createBankItem({ name: 'N', question: aChoice('q'), ...place }, write)],
  ['createInstrument', () => api.createInstrument({ code: 'C', definition: aDefinition(), ...place }, write)],
  ['clone', () => api.clone(ID, { code: 'C', version_id: PART, ...place }, write)],
  ['createCampaign', () => api.createCampaign({ ...terms, ...place, instrument_id: ID, template_version: 1 }, write)],
  ['addRemark', () => api.addRemark(ID, 'Call them', write)],
]

const header = (init: RequestInit, name: string) => new Headers(init.headers).get(name)
const bodyOf = (init: RequestInit) => (init.body ? (JSON.parse(String(init.body)) as object) : {})

describe('a survey without steps', () => {
  const steps = [{ title: 'You', first_question: 'q' }]
  const sentBy = async (send: () => Promise<unknown>) => {
    const calls = stubFetch()
    await send()
    return (bodyOf(calls[0].init) as { definition: object }).definition
  }

  it.each([
    ['createInstrument', (definition: Definition) => api.createInstrument({ code: 'C', definition, ...place }, write)],
    ['saveDraft', (definition: Definition) => api.saveDraft(ID, definition, change)],
    ['checkDefinition', (definition: Definition) => api.checkDefinition(definition)],
  ])('%s does not mention them, which an earlier server would refuse', async (_name, send) => {
    expect(await sentBy(() => send(aDefinition()))).not.toHaveProperty('steps')
    expect(await sentBy(() => send({ ...aDefinition([aChoice('q')]), steps }))).toHaveProperty('steps', steps)
  })
})

describe('every staff change matches the published contract', () => {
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

describe('a person’s own answers', () => {
  it.each<[string, () => Promise<unknown>]>([
    ['a draft', () => api.saveOwnAnswers(ID, { first: 'yes' }, 3)],
    ['the finished answers', () => api.sendOwnAnswers(ID, { first: 'yes' }, 3)],
  ])('go out as %s with a version and nothing that a stored request could be found by', async (_name, send) => {
    const calls = stubFetch()
    await send()
    const [{ path, init }] = calls
    const { headers } = operationOf(String(init.method), path)
    expect(headers).toContain('if-match')
    expect(header(init, 'If-Match')).toBe('"3"')
    expect(header(init, 'Idempotency-Key')).toBeNull()
    expect(bodyOf(init)).toEqual({ answers: { first: 'yes' } })
  })

  it('tell a busy server from a survey changed elsewhere', async () => {
    vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
    const fetching = vi.spyOn(globalThis, 'fetch')
    fetching.mockResolvedValueOnce(new Response('{}', { status: 429, headers: { 'Content-Type': 'application/json', 'Retry-After': '40' } }))
    await expect(api.saveOwnAnswers(ID, {}, 3)).rejects.toMatchObject({ constructor: SlowDownError, retryAfter: 40 })
    fetching.mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: 'conflict', message: 'Changed' } }), { status: 409, headers: { 'Content-Type': 'application/json' } }))
    await expect(api.saveOwnAnswers(ID, {}, 3)).rejects.toBeInstanceOf(OutdatedRecordError)
  })
})

describe('every read', () => {
  const lists: [string, (signal: AbortSignal) => Promise<unknown>][] = [
    ['bank questions', (signal) => api.listBankItems({ kind: 'date', archived: true }, 'next', signal)],
    ['bank versions', (signal) => api.listBankVersions(ID, 'next', signal)],
    ['surveys', (signal) => api.listInstruments('next', signal)],
    ['campaigns', (signal) => api.listCampaigns('open', 'next', signal)],
    ['answers', (signal) => api.listAnswerSets(ID, 'next', signal)],
    ['notes', (signal) => api.listRemarks(ID, 'next', signal)],
    ['own surveys', (signal) => api.listOwnSurveys('next', signal)],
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

  it.each<[string, () => Promise<unknown>]>([
    ['a survey', () => api.getInstrument(ID)],
    ['a version', () => api.getVersion(ID, PART)],
    ['figures', () => api.listFigures()],
    ['a campaign', () => api.getCampaign(ID)],
    ['an audience', () => api.countAudience(ID)],
    ['results', () => api.getResults(ID)],
    ['a set of answers', () => api.getAnswerSet(ID)],
    ['an own survey', () => api.getOwnSurvey(ID)],
  ])('of %s has a published address', async (_name, load) => {
    const calls = stubFetch()
    await load()
    expect(() => operationOf('GET', calls[0].path)).not.toThrow()
  })

  it('knows every field of the records these screens draw', () => {
    expect(Object.keys(aCampaign()).sort()).toEqual(answerFields(operationOf('GET', `/survey-campaigns/${ID}`).answer))
    expect(Object.keys(anOwnSurvey()).sort()).toEqual(answerFields(operationOf('GET', `/portal/surveys/${ID}`).answer))
  })

  it('offers each place a person’s access covers once, and none that has ended', async () => {
    const grant = { scope_type: 'SCHOOL', scope_id: ID, scope_ref: 'Kaaga', revoked_at: null }
    stubFetch(200, { grants: [grant, grant, { ...grant, scope_id: PART, revoked_at: '2026-01-01T00:00:00Z' }, { ...grant, scope_type: 'ORGANIZATION', scope_id: null, scope_ref: '' }] })
    expect(await api.listPlaces()).toEqual([
      { id: ID, type: 'SCHOOL', name: 'Kaaga' },
      { id: '', type: 'ORGANIZATION', name: 'Whole organization' },
    ])
  })
})

describe('the choices offered', () => {
  const enumOf = (name: string, field: string) => {
    const schema = resolved(contract.components.schemas[name].properties?.[field])
    return schema.enum
  }
  it('are the ones the server takes', () => {
    expect([...CAMPAIGN_MODES].sort()).toEqual([...(enumOf('SurveyCampaignCreate', 'mode') ?? [])].sort())
    expect([...CAMPAIGN_STATUSES].sort()).toEqual([...(enumOf('SurveyCampaignResponse', 'status') ?? [])].sort())
    expect([...QUESTION_KINDS].sort()).toEqual(Object.keys(contract.components.schemas.AnyQuestion.discriminator?.mapping ?? {}).sort())
  })
})

describe('the download of results', () => {
  it('asks for a fresh sign-in when the server does', async () => {
    const calls = stubFetch(403, { error: { code: 'step_up_required', message: 'Again' } })
    await expect(api.downloadResults(ID)).rejects.toBeInstanceOf(StepUpRequiredError)
    expect(() => operationOf('POST', calls[0].path)).not.toThrow()
  })

  it('returns the file', async () => {
    stubFetch(200, 'Question,Answer', 'text/csv')
    expect((await api.downloadResults(ID)).type).toContain('text/csv')
  })
})
