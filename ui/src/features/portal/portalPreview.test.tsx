import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactElement, ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { beneficiaryStore } from '@/lib/beneficiaryList'
import { AccessBudgetExceededError } from '@/lib/errors'
import { signInSession } from '@/lib/session'
import { runSessionTeardown } from '@/lib/sessionTeardown'
import type { PortalSurvey } from '@/lib/surveys'
import { stubServer } from '@/lib/testServer'
import { stubMemoryStorage } from '@/lib/testStorage'
import { MySurveys, SurveyPanel } from '@/pages/MySurveys'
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

const signIn = (role: string, scope: { kind: 'ORGANIZATION' }[]) =>
  signInSession({ role, scope, memberId: 'm-1', accountId: 'a-1', name: 'Sam Staff', initials: 'SS' })

const render = (element: ReactElement, client = new QueryClient()) =>
  renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>{element}</MemoryRouter>
    </QueryClientProvider>,
  )

function surveysPage() {
  const client = new QueryClient()
  client.setQueryData(['surveys', ID], [survey])
  return render(<MySurveys />, client)
}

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
    client.getQueryCache().build(client, { queryKey: ['portal-graduates'] }).setState({ status: 'error', error })
    expect(render(<MySurveys />, client)).toContain(error.message.replaceAll("'", '&#x27;'))
  })
})

describe('the linked graduate record', () => {
  it('tells its readers when the server names it and when the session ends', () => {
    signIn('Graduate', [])
    const heard = vi.fn(() => ownGraduateIdOf('m-1'))
    const stop = subscribeOwnGraduate(heard)
    rememberOwnGraduate(ID)
    rememberOwnGraduate(ID)
    expect(heard.mock.results.map((r) => r.value as string)).toEqual([ID])
    runSessionTeardown()
    expect(ownGraduateIdOf('m-1')).toBe('')
    stop()
    const calls = heard.mock.calls.length
    rememberOwnGraduate(ID)
    expect(heard).toHaveBeenCalledTimes(calls)
  })
})
