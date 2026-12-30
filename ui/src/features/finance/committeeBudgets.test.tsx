import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { scopedQueryKey } from '@/lib/scopedQueryKey'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { stubServer } from '@/lib/testServer'
import { createCommitteeBudgetsApi } from './api/committeeBudgetsApi'
import { HeadroomBar } from './components/budgetParts'
import { CommitteeBudgetWorkbench } from './components/CommitteeBudgetWorkbench'
import { VirementConsequence } from './components/VirementWizard'
import { aCommitteeBudget, aGovernanceLine as line } from './testBudgets'

const summary = aCommitteeBudget()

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

  it('names the committee of a budget from elsewhere, and still says that this one has none', () => {
    const client = new QueryClient()
    const theirs = aCommitteeBudget({ workspace_id: 'w-2', committee_name: 'Events committee' })
    client.setQueryData(scopedQueryKey(signedInUser, 'committee-budgets', 'list', null), { pages: [{ items: [theirs], next_cursor: null }], pageParams: [null] })
    const page = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <CommitteeBudgetWorkbench workspaceId="w-1" office="treasurer" isSafeguarding={false} canWrite />
      </QueryClientProvider>,
    )
    expect(page).toContain('Events committee')
    expect(page).toContain('This committee has no budget yet.')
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
