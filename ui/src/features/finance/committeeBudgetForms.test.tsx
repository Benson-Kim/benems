import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { scopedQueryKey } from '@/lib/scopedQueryKey'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import type { CommitteeBudget, Encumbrance, VarianceOverride, Virement } from './api/budgetTypes'
import { BudgetLinesForm, BudgetTermsForm } from './components/CommitteeBudgetForms'
import { OpenBudget } from './components/CommitteeBudgetWorkbench'
import { AllowOverrideForm, EncumbranceRegister, ReserveForm } from './components/EncumbranceRegister'
import { VirementList } from './components/VirementList'
import { VirementWizard } from './components/VirementWizard'
import { useBudgetMutations, useCeilingMutations, useEncumbranceMutations } from './hooks/useCommitteeBudgets'
import { sourceLabel } from './model/budgetGovernance'
import { aCommitteeBudget, aGovernanceLine } from './testBudgets'
import { amani, baraka } from './testRecords'

// The real one draws into the page's body.
vi.mock('@/components/ui/SidePanel', () => ({
  SidePanel: ({ title, subtitle, children, footer }: { title: string; subtitle?: string; children: ReactNode; footer: ReactNode }) => (
    <section aria-label={title}>
      {subtitle}
      {children}
      {footer}
    </section>
  ),
}))

const reservation: Encumbrance = {
  id: 'held-1',
  version: 1,
  budget_line_id: 'line-1',
  fund_pool_id: 'pool-1',
  fund_pool_code: 'GENERAL',
  fund_pool_name: 'General fund',
  currency: 'KES',
  source_type: 'PURCHASE_COMMITMENT',
  source_id: 'order-1',
  description: 'Bus hire order',
  original_minor: 250_000,
  remaining_minor: 250_000,
  disbursed_minor: 0,
  released_minor: 0,
  created_by: amani,
  created_at: '2027-02-01T08:00:00Z',
  updated_at: '2027-02-01T08:00:00Z',
}
const request: VarianceOverride = {
  id: 'over-1',
  version: 1,
  budget_line_id: 'line-1',
  amount_minor: 10_000,
  reason: 'Fuel costs more',
  status: 'REQUESTED',
  requested_by: amani,
  requested_at: '2027-02-01T08:00:00Z',
  approved_by: null,
  approved_at: null,
  ratified_motion_id: null,
}
const side = { line_id: 'line-1', category: 'TRAVEL', description: 'Buses', budget_id: 'budget-1', budget_title: 'Travel', workspace_id: 'w-1', committee_name: 'Schools committee' } as const
const move: Virement = {
  id: 'move-1',
  version: 1,
  source: side,
  target: { ...side, line_id: 'line-9', workspace_id: 'w-2', committee_name: 'Events committee' },
  currency: 'KES',
  amount_minor: 10_000,
  reason: 'They pay for lunch',
  tier: 'CROSS_COMMITTEE',
  status: 'PROPOSED',
  proposed_by: amani,
  proposed_at: '2027-02-01T08:00:00Z',
  approved_by: null,
  approved_at: null,
  ratified_motion_id: null,
  accepted_by: null,
  accepted_at: null,
  executed_at: null,
}

const key = (...parts: unknown[]) => scopedQueryKey(signedInUser, 'committee-budgets', ...parts)
const page = (...items: unknown[]) => ({ pages: [{ items, next_cursor: null }], pageParams: [null] })

function draw(node: ReactNode, moves: Virement[] = []) {
  const client = new QueryClient()
  client.setQueryData(key('encumbrances', 'line-1'), page(reservation))
  client.setQueryData(key('overrides', 'line-1'), page(request))
  client.setQueryData(key('virements', 'budget-1'), page(...moves))
  client.setQueryData(key('pools', 'budget-1'), [])
  return renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>)
}
/** The words on the buttons, so that a word elsewhere on the page never counts. */
const buttonsOf = (markup: string) => [...markup.matchAll(/<button[^>]*>(.*?)<\/button>/gs)].map(([, inner]) => inner!.replace(/<[^>]*>/g, '').trim())

const nothing = () => undefined
const done = { onClose: nothing, onSaved: nothing }
const open = (own: Partial<CommitteeBudget> = {}, canWrite = true, isElsewhere = false) => (
  <OpenBudget budget={aCommitteeBudget(own)} others={[]} isElsewhere={isElsewhere} isSafeguarding={false} canWrite={canWrite} />
)
const register = (own_office: string | null, canWrite = true) => (
  <EncumbranceRegister budget={aCommitteeBudget({ own_office })} line={aGovernanceLine()} isSafeguarding={false} canWrite={canWrite} />
)

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role: 'Finance officer', scope: [{ kind: 'ORGANIZATION' }] })
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('an open budget', () => {
  it.each([
    ['treasurer', 'DRAFT', ['Edit', 'Edit lines', 'Send to be ratified']],
    ['treasurer', 'PENDING_RATIFICATION', ['Back to draft']],
    ['chair', 'PENDING_RATIFICATION', ['Back to draft', 'Ratify']],
    ['approver', 'PENDING_RATIFICATION', ['Back to draft', 'Ratify']],
    ['treasurer', 'ACTIVE', ['Move money', 'Show reserved money']],
    ['chair', 'ACTIVE', ['Show reserved money']],
    ['member', 'PENDING_RATIFICATION', []],
  ] as const)('offers the %s of a budget that is %s only their own steps', (own_office, status, steps) => {
    expect(buttonsOf(draw(open({ own_office, status })))).toEqual(steps)
  })

  it('changes nothing once the committee is closed, but still shows what is reserved', () => {
    expect(buttonsOf(draw(open({ own_office: 'treasurer', status: 'ACTIVE' }, false)))).toEqual(['Show reserved money'])
    expect(buttonsOf(draw(open({ own_office: 'chair', status: 'PENDING_RATIFICATION' }, false)))).toEqual([])
  })

  it('names the committee when it is another of the reader’s own', () => {
    expect(draw(open({}, true, true))).toContain('Schools committee')
    expect(draw(open())).not.toContain('Schools committee')
  })

  it('leaves the steps of another committee’s budget to the page of that committee', () => {
    const theirs = draw(open({ own_office: 'treasurer', status: 'ACTIVE' }, true, true))
    expect(buttonsOf(theirs)).toEqual(['Show reserved money'])
    expect(theirs).toContain('To change this budget, open the page of the committee “Schools committee”.')
    expect(draw(open({ own_office: 'member', status: 'ACTIVE' }, true, true))).not.toContain('To change this budget')
  })
})

describe('money reserved under a line', () => {
  it.each([
    ['treasurer', true, ['Reserve money', 'Ask to pass the ceiling', 'Give back']],
    ['chair', true, ['Allow']],
    ['approver', true, ['Allow']],
    ['member', true, []],
    ['treasurer', false, ['Give back']],
    ['chair', false, []],
  ] as const)('offers the %s their own steps, with an open committee: %s', (office, canWrite, steps) => {
    expect(buttonsOf(draw(register(office, canWrite)))).toEqual(steps)
  })

  it('is never for an event allocation here, because no payment would find it', () => {
    const Form = () => <ReserveForm budget={aCommitteeBudget()} line={aGovernanceLine()} isSafeguarding mutations={useEncumbranceMutations()} {...done} />
    const page = draw(<Form />)
    expect(page).toContain(sourceLabel.SAFEGUARDING_CASE)
    expect(page).not.toContain(sourceLabel.MISSION_ALLOCATION)
  })
})

describe('allowing a line to pass its ceiling', () => {
  it('says what the ceiling becomes and not only by how much it rises', () => {
    const Form = () => <AllowOverrideForm budget={aCommitteeBudget()} line={aGovernanceLine({ variance_override_minor: 5_000 })} row={request} mutations={useCeilingMutations()} {...done} />
    expect(draw(<Form />)).toContain('from KES 10,050.00 to KES 10,150.00')
  })
})

describe('moves between lines', () => {
  const List = ({ office, id }: { office: string; id: string }) => (
    <VirementList budget={aCommitteeBudget({ own_office: office, workspace_id: id })} mutations={useCeilingMutations()} onSaved={nothing} />
  )
  const agreed: Virement = { ...move, status: 'SOURCE_APPROVED', approved_by: baraka }

  it('are agreed by the chair who gives the money and accepted by the chair who gets it', () => {
    expect(buttonsOf(draw(<List office="chair" id="w-1" />, [move]))).toEqual(['Agree'])
    expect(buttonsOf(draw(<List office="chair" id="w-2" />, [move]))).toEqual([])
    expect(buttonsOf(draw(<List office="chair" id="w-2" />, [agreed]))).toEqual(['Accept'])
    expect(buttonsOf(draw(<List office="treasurer" id="w-1" />, [move]))).toEqual([])
  })
})

describe('every field for free words', () => {
  const budget = aCommitteeBudget()
  const Terms = ({ isSafeguarding }: { isSafeguarding: boolean }) => (
    <BudgetTermsForm workspaceId="w-1" budget={null} others={[]} isSafeguarding={isSafeguarding} mutations={useBudgetMutations()} {...done} />
  )
  const Lines = ({ isSafeguarding }: { isSafeguarding: boolean }) => <BudgetLinesForm budget={budget} isSafeguarding={isSafeguarding} mutations={useBudgetMutations()} {...done} />
  const Reserve = ({ isSafeguarding }: { isSafeguarding: boolean }) => (
    <ReserveForm budget={budget} line={aGovernanceLine()} isSafeguarding={isSafeguarding} mutations={useEncumbranceMutations()} {...done} />
  )
  const Move = ({ isSafeguarding }: { isSafeguarding: boolean }) => (
    <VirementWizard budget={budget} targets={[budget]} isSafeguarding={isSafeguarding} mutations={useCeilingMutations()} {...done} />
  )

  it.each([
    ['terms', Terms],
    ['lines', Lines],
    ['reservation', Reserve],
    ['move', Move],
  ])('asks for no names: %s', (_, Form) => {
    expect(draw(<Form isSafeguarding={false} />)).toContain('Never name a student or graduate.')
    expect(draw(<Form isSafeguarding />)).toContain('Never name the child or the case.')
  })
})
