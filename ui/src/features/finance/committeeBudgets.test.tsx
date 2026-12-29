import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { scopedQueryKey } from '@/lib/scopedQueryKey'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { stubServer } from '@/lib/testServer'
import type { CommitteeBudget, GovernanceLine } from './api/budgetTypes'
import { createCommitteeBudgetsApi } from './api/committeeBudgetsApi'
import { HeadroomBar } from './components/budgetParts'
import { CommitteeBudgetWorkbench } from './components/CommitteeBudgetWorkbench'
import { VirementConsequence } from './components/VirementWizard'

const line = (own: Partial<GovernanceLine> = {}): GovernanceLine => ({
  id: 'line-1',
  version: 1,
  position: 1,
  category: 'TRAVEL',
  description: 'Buses',
  currency: 'KES',
  is_admin_overhead: false,
  original_approved_minor: 1_000_000,
  approved_minor: 1_000_000,
  variance_override_minor: 0,
  encumbered_minor: 250_000,
  disbursed_minor: 250_000,
  cumulative_virement_out_minor: 0,
  ...own,
})

const summary = {
  id: 'budget-1',
  version: 4,
  workspace_id: 'w-1',
  committee_name: 'Schools committee',
  is_shared: false,
  hierarchy_level: 'COMMITTEE',
  subject_id: null,
  subject_name: '',
  title: 'Travel this year',
  currency: 'KES',
  starts_on: '2027-01-01',
  ends_on: '2027-12-31',
  status: 'ACTIVE',
  totals: { approved_minor: 1_000_000, variance_override_minor: 0, encumbered_minor: 250_000, disbursed_minor: 250_000 },
  created_at: '2027-01-01T08:00:00Z',
  updated_at: '2027-01-01T08:00:00Z',
} satisfies Partial<CommitteeBudget>

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role: 'Finance officer', scope: [{ kind: 'ORGANIZATION' }] })
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('the budget workbench', () => {
  it('says the same figures in words as the bar shows', () => {
    const page = renderToStaticMarkup(<HeadroomBar figures={line()} currency="KES" />)
    expect(page).toContain('Paid KES 2,500.00, Reserved KES 2,500.00, Left KES 5,000.00')
    expect(page).toContain('width:50%')
  })

  it('names both ceilings and what each becomes before money moves', () => {
    const page = renderToStaticMarkup(
      <VirementConsequence
        move={{ source: line(), target: line(), amount: 50_000, isSameCommittee: false, smallMax: 100_000 }}
        sourceName="Buses"
        targetName="Lunches"
        currency="KES"
      />,
    )
    expect(page).toContain('The ceiling of <strong>Buses</strong> goes down from KES 10,000.00 to KES 9,500.00.')
    expect(page).toContain('The ceiling of <strong>Lunches</strong> goes up from KES 10,000.00 to KES 10,500.00.')
    expect(page).toContain('the chair of the other committee has to accept it')
  })

  it('offers a new budget to the treasurer only, and to nobody once the committee is closed', () => {
    const client = new QueryClient()
    client.setQueryData(scopedQueryKey(signedInUser, 'committee-budgets', 'list', null), { pages: [{ items: [summary], next_cursor: null }], pageParams: [null] })
    const render = (office: string, canWrite = true) =>
      renderToStaticMarkup(
        <QueryClientProvider client={client}>
          <MemoryRouter>
            <CommitteeBudgetWorkbench workspaceId="w-1" office={office} isSafeguarding={false} canWrite={canWrite} />
          </MemoryRouter>
        </QueryClientProvider>,
      )
    expect(render('treasurer')).toContain('New budget')
    expect(render('treasurer')).toContain('Travel this year')
    expect(render('chair')).not.toContain('New budget')
    expect(render('treasurer', false)).not.toContain('New budget')
  })
})

describe('the budget client', () => {
  it('sends the version seen, a key for the change and the chosen motion', async () => {
    const calls = stubServer({
      'POST /finance/budgets/budget-1/ratify': { body: summary },
      'PUT /finance/budgets/budget-1/lines': { body: summary },
      'POST /finance/virements/move-1/approve': { body: {} },
    })
    const api = createCommitteeBudgetsApi('/api/v1')
    await api.ratify('budget-1', 'motion-1', { key: 'k-1', version: 3 })
    await api.replaceLines('budget-1', [], { key: 'k-2', version: 4 })
    await api.approveVirement('move-1', null, { key: 'k-3', version: 1 })
    expect(calls.map(({ body, ifMatch, key }) => ({ body, ifMatch, key }))).toEqual([
      { body: { motion_id: 'motion-1' }, ifMatch: '"3"', key: 'k-1' },
      { body: { lines: [] }, ifMatch: '"4"', key: 'k-2' },
      { body: { motion_id: null }, ifMatch: '"1"', key: 'k-3' },
    ])
  })
})
