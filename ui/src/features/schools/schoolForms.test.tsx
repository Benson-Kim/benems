import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { signInSession, signOutSession } from '@/lib/session'
import { stubServer } from '@/lib/testServer'
import { stubMemoryStorage } from '@/lib/testStorage'
import { ServerSchools } from '@/pages/ServerSchools'
import { cleanedCode, cleanedDraft, codeProblem, detailsOf, draftOf } from './schoolDraft'
import { SchoolDrawer } from './SchoolDrawer'
import { createSchoolsApi } from './schoolsApi'
import { confirmStep } from './schoolSteps'
import { SCHOOL_CATEGORIES, schoolChoicesKey, type ServerSchool } from './serverSchools'

vi.mock('@/components/ui/SidePanel', () => ({ SidePanel: ({ children }: { children: ReactNode }) => <section>{children}</section> }))
vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

interface Contract {
  components: { schemas: Record<string, { properties: Record<string, unknown>; enum?: string[] }> }
}
const documents = import.meta.glob<string>('../../../../api/openapi/benems.openapi.json', { query: '?raw', import: 'default', eager: true })
const { schemas } = (JSON.parse(Object.values(documents)[0]) as Contract).components

const hilltop: ServerSchool = {
  id: 's-1',
  version: 4,
  code: 'HIL-01',
  name: 'Hilltop School',
  category: 'County',
  county: 'Meru',
  school_type: 'Girls, boarding',
  archived_at: null,
  archive_reason: '',
}

const signIn = (role: string, isTied = role === 'School representative') =>
  signInSession({ memberId: 'm-1', accountId: 'a-1', name: 'Amani Test', initials: 'AT', role, scope: [isTied ? { kind: 'SCHOOL', schoolName: 'Hilltop School' } : { kind: 'ORGANIZATION' }], activeGrantId: 'g-1' })

function page(role: string, ...schools: ServerSchool[]) {
  signIn(role)
  return drawn(...schools)
}

function drawn(...schools: ServerSchool[]) {
  const client = new QueryClient()
  client.setQueryData(schoolChoicesKey, schools)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ServerSchools />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(stubMemoryStorage)
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('the list of schools', () => {
  it.each(['System Admin', 'Leadership coordinator', 'Records steward'])('lets a %s add and change schools', (role) => {
    const html = page(role, hilltop)
    expect(html).toContain('Add a school')
    expect(html).toContain('aria-label="Actions for Hilltop School"')
  })

  it.each(['School liaison', 'School representative'])('is only read by a %s', (role) => {
    const html = page(role, hilltop)
    expect(html).toContain('Hilltop School')
    expect(html).not.toContain('Add a school')
    expect(html).not.toContain('Actions for')
    expect(html).not.toContain('Archived')
  })

  it('offers a new school only with access to the whole organization', () => {
    signIn('Records steward', true)
    const html = drawn(hilltop)
    expect(html).not.toContain('Add a school')
    expect(html).toContain('Actions for Hilltop School')
  })

  it('does not blame a search when there is no school', () => {
    expect(page('School representative')).toContain('There are no schools to show you yet.')
  })
})

describe('the form of a school', () => {
  const form = (role: string, closed: string | null = null) => {
    signIn(role)
    return renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <SchoolDrawer school={hilltop} closed={closed} onClose={() => undefined} onSaved={() => undefined} />
      </QueryClientProvider>,
    )
  }
  const nameField = (html: string) => html.split('>Name<')[1].split('/>')[0]

  it('locks the name for those who may not change it, and says why', () => {
    expect(nameField(form('Records steward'))).toContain('disabled=""')
    expect(form('Records steward')).toContain('Only an access administrator can change the name')
    expect(nameField(form('System Admin'))).not.toContain('disabled=""')
  })

  it('says why it closed instead of vanishing', () => {
    const html = form('System Admin', 'This school is no longer in this list.')
    expect(html).toContain('This school is no longer in this list.')
    expect(html).not.toContain('>Name<')
  })
})

describe('the question before a school', () => {
  it('is archived asks for a reason and says who keeps what', () => {
    expect(confirmStep(hilltop)).toMatchObject({ title: 'Archive Hilltop School?', confirm: 'Archive', needsReason: true })
    expect(confirmStep(hilltop).consequence).toContain('people with access to it keep that access')
  })

  it('is restored promises only what the archive took away', () => {
    const asked = confirmStep({ ...hilltop, archived_at: '2026-01-01T00:00:00Z' })
    expect(asked).toMatchObject({ title: 'Restore Hilltop School?', confirm: 'Restore' })
    expect(asked.consequence).not.toContain('access')
  })
})

describe('what is typed about a school', () => {
  it('is cleaned like the server does it', () => {
    expect(cleanedCode(' kis-01 ')).toBe('KIS-01')
    expect(cleanedDraft({ ...draftOf(null), name: ' Lakeside   School ' }).name).toBe('Lakeside School')
  })

  it.each(['', '-KIS', 'KIS-', 'KIS 01', 'KIS_01', 'A'.repeat(33)])('refuses the code "%s"', (code) => {
    expect(codeProblem(code)).toMatch(/^Give the school a code/)
  })

  it.each(['K', 'NAK', 'KIS-01', 'A/1', 'A'.repeat(32)])('takes the code "%s"', (code) => {
    expect(codeProblem(code)).toBeNull()
  })

  it('needs a name and a category', () => {
    expect(detailsOf(draftOf(null))).toBe('Enter the name of the school.')
    expect(detailsOf({ ...draftOf(null), name: 'Hilltop School' })).toBe('Choose a category.')
    expect(detailsOf(draftOf(hilltop))).toEqual({ name: 'Hilltop School', category: 'County', county: 'Meru', school_type: 'Girls, boarding' })
  })
})

describe('what is sent about a school', () => {
  it('names only fields the server knows', () => {
    expect(Object.keys(schemas.SchoolCreate.properties).sort()).toEqual(['code', ...Object.keys(draftOf(null))].sort())
    expect(Object.keys(schemas.SchoolUpdate.properties).sort()).toEqual(Object.keys(draftOf(null)).sort())
    expect(schemas.SchoolCategory.enum).toEqual([...SCHOOL_CATEGORIES])
    for (const field of Object.keys(hilltop)) expect(schemas.SchoolResponse.properties).toHaveProperty(field)
  })

  it('carries a key, and the version of a school that exists', async () => {
    const sent = stubServer({
      'POST /schools': { status: 201, body: hilltop },
      'PATCH /schools/s-1': { body: hilltop },
      'POST /schools/s-1/archive': { body: hilltop },
      'POST /schools/s-1/restore': { body: hilltop },
    })
    const api = createSchoolsApi('/api/v1')
    await api.add({ code: 'HIL-01', name: 'Hilltop School', category: 'County', county: '', school_type: '' }, { key: 'k-1' })
    await api.update('s-1', { county: 'Embu' }, { key: 'k-2', version: 4 })
    await api.archive('s-1', 'Closed', { key: 'k-3', version: 5 })
    await api.restore('s-1', { key: 'k-4', version: 6 })
    expect(sent.map(({ key, ifMatch, body }) => [key, ifMatch, body])).toEqual([
      ['k-1', null, { code: 'HIL-01', name: 'Hilltop School', category: 'County', county: '', school_type: '' }],
      ['k-2', '"4"', { county: 'Embu' }],
      ['k-3', '"5"', { reason: 'Closed' }],
      ['k-4', '"6"', {}],
    ])
  })
})
