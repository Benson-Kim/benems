import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactElement, ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { beneficiaryStore } from '@/lib/beneficiaryList'
import { AccessBudgetExceededError } from '@/lib/errors'
import type { DutyScope } from '@/lib/missionTypes'
import { usePortalGraduateState } from '@/lib/portal'
import { signInSession } from '@/lib/session'
import { runSessionTeardown } from '@/lib/sessionTeardown'
import type { PortalSurvey } from '@/lib/surveys'
import { listOf, stubServer } from '@/lib/testServer'
import { stubMemoryStorage } from '@/lib/testStorage'
import { MySurveys, SurveyPanel } from '@/pages/MySurveys'
import { fetchOwnRecord } from '@/features/beneficiaries/serverBeneficiaries'
import { ownGraduateIdOf, rememberOwnGraduate, subscribeOwnGraduate } from './ownGraduate'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

vi.mock('@/components/ui/SidePanel', () => ({
  SidePanel: ({ children, footer }: { children: ReactNode; footer: ReactNode }) => (
    <>
      {children}
      {footer}
    </>
  ),
}))

const ID = '6f1c0a52-0000-4000-8000-000000000001'
const own = { id: ID, kh_code: 'KH-1001', full_name: 'Amina Test', stage: 'Graduate', school_name: 'Hilltop School', level: 'Year 1', county: 'Meru' }
const staffRow = { ...own, status: 'Active', school_id: 's1', case_owner: '', last_contact_on: null, version: 1, archived_at: null, archive_reason: '' }

const survey: PortalSurvey = {
  id: 's1',
  version: 1,
  assignedOn: '2026-01-05',
  due: '2026-02-05',
  collectedOn: null,
  answers: {},
  instrument: { id: 'i1', title: 'Yearly check-in', version: 2, questions: [{ id: 'q1', kind: 'text', text: 'How are you?' }] },
}

const signIn = (role: string, scope: DutyScope[]) =>
  signInSession({ role, scope, memberId: 'm-1', accountId: 'a-1', name: 'Sam Staff', initials: 'SS' })

const render = (element: ReactElement, client = new QueryClient()) =>
  renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>{element}</MemoryRouter>
    </QueryClientProvider>,
  )

function surveysPage() {
  const client = new QueryClient()
  client.setQueryData(['own-graduate'], true)
  client.setQueryData(['surveys', ID], [survey])
  return render(<MySurveys />, client)
}

/** Runs a read the page has asked for, which rendering to text does not start by itself. */
const answer = (client: QueryClient, key: string) => client.getQueryCache().find({ queryKey: [key] })?.fetch()

beforeEach(() => {
  stubMemoryStorage()
  stubServer({ 'GET /me/beneficiary': { body: own }, [`GET /beneficiaries/${ID}`]: { body: staffRow } })
})

afterEach(() => {
  runSessionTeardown()
  vi.unstubAllGlobals()
})

describe('surveys in the portal', () => {
  it('lets staff look at a survey, and not answer it', async () => {
    signIn('Scholarship coordinator', [{ kind: 'ORGANIZATION' }])
    await beneficiaryStore.refreshOne(ID)
    const html = surveysPage()
    expect(html).toContain('>View</button>')
    expect(html).not.toContain('>Answer</button>')
    const panel = render(<SurveyPanel graduateId={ID} survey={survey} isOwn={false} onClose={() => undefined} />)
    expect(panel).toContain('Not answered')
    expect(panel).not.toContain('Send answers')
  })

  it('lets the graduate answer their own', async () => {
    signIn('Graduate', [])
    await beneficiaryStore.refreshOne(ID)
    expect(surveysPage()).toContain('>Answer</button>')
    expect(render(<SurveyPanel graduateId={ID} survey={survey} isOwn onClose={() => undefined} />)).toContain('Send answers')
  })

  it('shows the words of the server when too many records were opened', () => {
    signIn('Scholarship coordinator', [{ kind: 'ORGANIZATION' }])
    const error = new AccessBudgetExceededError('hour', 100)
    const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
    client.setQueryData(['own-graduate'], true)
    client.getQueryCache().build(client, { queryKey: ['portal-graduates'] }).setState({ status: 'error', error })
    expect(render(<MySurveys />, client)).toContain(error.message.replaceAll("'", '&#x27;'))
  })
})

const Offered = () => usePortalGraduateState().graduates.map((g) => g.name).sort().join()

describe('staff who are graduates too', () => {
  const other = { ...staffRow, id: '6f1c0a52-0000-4000-8000-000000000002', full_name: 'Baraka Test', school_name: 'Lakeside School' }

  it('opens their own portal, wherever their school is, and keeps their record out of the staff ones', async () => {
    const sent = stubServer({ 'GET /me/beneficiary': { body: own }, 'GET /beneficiaries?stage=Graduate&limit=100': listOf(other) })
    signIn('Scholarship coordinator', [{ kind: 'SCHOOL', schoolName: 'Lakeside School' }])
    const client = new QueryClient()
    client.setQueryData(['surveys', ID], [survey])
    client.setQueryData(['surveys', other.id], [survey])

    render(<MySurveys />, client)
    await answer(client, 'portal-graduates')
    // Nobody else's record opens while their own is still on its way.
    const waiting = render(<MySurveys />, client)
    expect(waiting).toContain('Loading graduate profiles')
    expect(waiting).not.toContain('>View</button>')

    await answer(client, 'own-graduate')
    const html = render(<MySurveys />, client)
    expect(html).toContain('>Answer</button>')
    expect(html).toContain('Amina Test')
    expect(render(<Offered />, client)).toBe('Amina Test,Baraka Test')
    expect(beneficiaryStore.list().map((row) => row.id)).toEqual([other.id])
    expect(sent.map((request) => request.path)).toContain('/me/beneficiary')
  })

  it('previews a graduate when no record is linked to them', async () => {
    stubServer({ 'GET /beneficiaries?stage=Graduate&limit=100': listOf(other) })
    signIn('Scholarship coordinator', [{ kind: 'ORGANIZATION' }])
    const client = new QueryClient()
    client.setQueryData(['surveys', other.id], [survey])
    render(<MySurveys />, client)
    await Promise.all([answer(client, 'portal-graduates'), answer(client, 'own-graduate')])
    expect(render(<MySurveys />, client)).toContain('>View</button>')
  })
})

describe('the linked graduate record', () => {
  it('is nobody until the linked beneficiary graduates', async () => {
    signIn('Scholarship coordinator', [{ kind: 'ORGANIZATION' }])
    await fetchOwnRecord()
    expect(ownGraduateIdOf('m-1')).toBe(ID)
    stubServer({ 'GET /me/beneficiary': { body: { ...own, stage: 'University' } } })
    await fetchOwnRecord()
    expect(ownGraduateIdOf('m-1')).toBe('')
  })

  it('tells its readers when the server names it and when the session ends', () => {
    signIn('Graduate', [])
    const heard = vi.fn(() => ownGraduateIdOf('m-1'))
    const stop = subscribeOwnGraduate(heard)
    const record = { id: ID, name: 'Amina Test' }
    rememberOwnGraduate(record)
    rememberOwnGraduate({ ...record })
    expect(heard.mock.results.map((r) => r.value as string)).toEqual([ID])
    runSessionTeardown()
    expect(ownGraduateIdOf('m-1')).toBe('')
    stop()
    const calls = heard.mock.calls.length
    rememberOwnGraduate(record)
    expect(heard).toHaveBeenCalledTimes(calls)
  })
})
