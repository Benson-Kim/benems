import { afterEach, describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { beneficiaryStore } from '@/lib/beneficiaryList'
import { fetchDashboardSummary } from '@/lib/dashboard'
import { resetMockData } from '@/lib/mockStore'
import { setViewAs, signedInUser } from '@/lib/session'
import { Dashboard } from './Dashboard'

async function render() {
  const client = new QueryClient()
  client.setQueryData(['dashboard-summary', signedInUser.memberId, signedInUser.role, signedInUser.scope], await fetchDashboardSummary())
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => {
  setViewAs(null)
  resetMockData()
})

describe('Dashboard', () => {
  it('tells staff without beneficiary records why there are no figures', async () => {
    setViewAs({ role: 'School liaison', scope: [{ kind: 'SCHOOL', schoolName: 'Kaaga Girls' }] })
    const html = await render()
    expect(html).toContain('No caseload figures for your role')
    expect(html).toContain('School liaison')
    expect(html).not.toContain('Nobody needs follow-up')
    expect(html).not.toContain('All registered')
  })

  it('links to everyone who needs attention, by status', async () => {
    setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
    const html = await render()
    expect(html).toContain('href="/beneficiaries?status=Needs+Follow-up"')
    expect(html).toContain('href="/beneficiaries?status=On+Hold"')
    expect(html).toContain('longest without contact first')
  })

  it('says so when someone who needs attention has no case owner', async () => {
    setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
    beneficiaryStore.create({ name: 'Nobody Assigned', initials: 'NA', stage: 'Secondary student', school: 'Kaaga Boys', level: 'Form 1', county: 'Meru', caseOwner: '', status: 'On Hold', lastContact: 'No contact yet' })
    expect(await render()).toContain('Kaaga Boys · No case owner')
  })
})
