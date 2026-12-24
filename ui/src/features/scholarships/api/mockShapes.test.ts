import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetMockData } from '@/lib/mockStore'
import { setViewAs } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { mockPortalApi, mockStaffApi } from './mockAdapter'
import type { ApplicationQuery } from './types'

interface Schema {
  $ref?: string
  anyOf?: Schema[]
  type?: string
  enum?: unknown[]
  const?: unknown
  properties?: Record<string, Schema>
  items?: Schema
}

const documents = import.meta.glob<string>('../../../../../api/openapi/benems.openapi.json', { query: '?raw', import: 'default', eager: true })
const schemas = (JSON.parse(Object.values(documents)[0] ?? '{}') as { components: { schemas: Record<string, Schema> } }).components.schemas

const TYPES: Record<string, (value: unknown) => boolean> = {
  string: (value) => typeof value === 'string',
  integer: Number.isInteger,
  boolean: (value) => typeof value === 'boolean',
  null: (value) => value === null,
  array: Array.isArray,
  object: (value) => typeof value === 'object' && value !== null && !Array.isArray(value),
}

/** Every way a value differs from what the server's own description promises. */
function differences(value: unknown, schema: Schema, at: string): string[] {
  if (schema.$ref) return differences(value, schemas[schema.$ref.split('/').at(-1) ?? ''], at)
  if (schema.anyOf) {
    const tried = schema.anyOf.map((option) => differences(value, option, at))
    return tried.some((found) => found.length === 0) ? [] : (tried.toSorted((a, b) => b.length - a.length)[0] ?? [])
  }
  if (schema.enum && !schema.enum.includes(value)) return [`${at}: ${JSON.stringify(value)} is not one of ${schema.enum.join(', ')}`]
  if (schema.type && !TYPES[schema.type](value)) return [`${at}: expected ${schema.type}, got ${JSON.stringify(value)}`]
  if (Array.isArray(value)) return value.flatMap((item, index) => differences(item, schema.items ?? {}, `${at}[${index}]`))
  if (!schema.properties) return []
  const record = value as Record<string, unknown>
  const names = new Set([...Object.keys(record), ...Object.keys(schema.properties)])
  return [...names].flatMap((name) => {
    const expected = schema.properties?.[name]
    if (!expected) return [`${at}.${name}: the server does not send this`]
    return name in record ? differences(record[name], expected, `${at}.${name}`) : [`${at}.${name}: missing`]
  })
}

const matches = (value: unknown, name: string) => expect(differences(value, schemas[name], name)).toEqual([])
const everything: ApplicationQuery = { search: '', cycleId: '', state: '', sort: 'reference_code' }

beforeEach(() => {
  stubMemoryStorage()
  resetMockData()
  setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
})

afterEach(() => {
  setViewAs(null)
  vi.unstubAllGlobals()
})

describe('the demo answers in the shapes the server documents', () => {
  it('for staff', async () => {
    const list = await mockStaffApi.listApplications(everything, null)
    expect(list.items.length).toBeGreaterThan(3)
    matches(list, 'ScholarshipApplicationListResponse')
    matches(await mockStaffApi.getSummary(), 'ScholarshipSummaryResponse')
    matches(await mockStaffApi.listCycles(null), 'ScholarshipCycleListResponse')
    for (const { id } of list.items) {
      matches(await mockStaffApi.getApplication(id), 'ScholarshipApplicationDetailResponse')
      matches(await mockStaffApi.listAssignments(id), 'ScholarshipAssignmentListResponse')
      matches({ items: await mockStaffApi.listDecisions(id) }, 'ScholarshipDecisionListResponse')
    }
    const awards = await mockStaffApi.listAwards({}, null)
    expect(awards.items.length).toBeGreaterThan(0)
    matches(awards, 'ScholarshipAwardListResponse')
    for (const { id } of awards.items) matches(await mockStaffApi.getAward(id), 'ScholarshipAwardDetailResponse')
  })

  it('for a graduate’s page', async () => {
    const [award] = (await mockStaffApi.listAwards({}, null)).items
    matches(await mockPortalApi.listMine(award.graduate_id, null), 'PortalScholarshipApplicationListResponse')
    matches(await mockPortalApi.getMine(award.application_id), 'PortalScholarshipApplicationResponse')
    matches(await mockPortalApi.awardHistory(award.application_id, null), 'PortalScholarshipAwardHistoryResponse')
  })
})
