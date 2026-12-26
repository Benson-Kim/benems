import type { ReactElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { scopedQueryKey } from '@/lib/scopedQueryKey'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import type { MajorityCase, OwnConsent } from './api/types'
import { AdultConsentGate, MajorityQueuePage } from './index'
import { consentInput, consentProblem, inviteProblem, mayInvite, verifyInput, verifyProblem } from './model/rules'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const aCase = (change: Partial<MajorityCase> = {}): MajorityCase => ({
  id: 'c-1', version: 1, beneficiary_id: 'b-1', kh_code: 'KH-0012', full_name: 'Baraka Example', school_name: 'Moi Girls', stage: 'Graduate', status: 'pending_verification', date_of_birth: null, birth_year: 2007, verified_by_id: null, verified_at: null, verification_note: '', evidence_document_ref: '', decision_note: '', invitation_expires_at: null, completed_at: null, guardian_grants_sunset: 0, created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z', ...change,
})
const asked = (change: Partial<OwnConsent> = {}): OwnConsent => ({
  id: 'c-1', status: 'waiting', policy_version: 'v1', completed_at: null, questions: [{ purpose: 'programme_records', required: true }, { purpose: 'public_stories', required: false }], ...change,
})

const signIn = (role: string) =>
  signInSession({ memberId: 'm-1', accountId: 'a-1', name: 'Amani Test', initials: 'AT', role, scope: role === 'Graduate' ? [] : [{ kind: 'ORGANIZATION' }], activeGrantId: 'g-1' })

function show(element: ReactElement, part: unknown[], data: unknown) {
  const client = new QueryClient()
  client.setQueryData(scopedQueryKey(signedInUser, 'majority-transitions', ...part), data)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>{element}</MemoryRouter>
    </QueryClientProvider>,
  )
}
const queue = (...items: MajorityCase[]) => show(<MajorityQueuePage />, ['list', null], { pages: [{ items, next_cursor: null }], pageParams: [null] })
const gate = (answer: OwnConsent) => show(<AdultConsentGate>The portal</AdultConsentGate>, ['own-consent'], answer)

beforeEach(stubMemoryStorage)
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('the list of new adults', () => {
  it('offers each step to those who may take it', () => {
    signIn('Records steward')
    expect(queue(aCase())).toContain('Confirm birth date')
    expect(queue(aCase({ status: 'verified_eligible', verified_by_id: 'a-2' }))).not.toContain('Open portal')
    signIn('System Admin')
    expect(queue(aCase({ status: 'verified_eligible', verified_by_id: 'a-2' }))).toContain('Open portal')
    signIn('Leadership coordinator')
    expect(queue(aCase())).toContain('Baraka Example')
    expect(queue(aCase())).not.toContain('Actions')
  })

  it('keeps the person who confirmed the age from opening the portal', () => {
    const row = aCase({ status: 'verified_eligible', verified_by_id: 'a-1' })
    expect(mayInvite(row, 'a-1', 0)).toBe(false)
    expect(mayInvite(row, 'a-2', 0)).toBe(true)
  })

  it('lets an invitation be sent again only once it ran out', () => {
    const row = aCase({ status: 'portal_invited', verified_by_id: 'a-2', invitation_expires_at: '2026-05-04T00:00:00Z' })
    const end = Date.parse('2026-05-04T00:00:00Z')
    expect([mayInvite(row, 'a-1', end - 1), mayInvite(row, 'a-1', end)]).toEqual([false, true])
  })
})

describe('what is checked before it is sent', () => {
  it('needs a document and a date, or a year where the date is unknown', () => {
    expect(verifyProblem(verifyInput('', '2007-05-04', '', ''))).toContain('document')
    expect(verifyProblem(verifyInput('File 12', '', '', ''))).toContain('birth date')
    expect(verifyProblem(verifyInput('File 12', '', '07', ''))).toContain('four digits')
    expect(verifyInput('File 12', '2007-05-04', '1999', '')).toMatchObject({ date_of_birth: '2007-05-04', birth_year: null })
    expect(verifyProblem(verifyInput('File 12', '', '2007', ''))).toBeNull()
  })

  it('needs an address and a reason to invite', () => {
    expect(inviteProblem({ email: 'nobody', reason: 'x' })).toContain('email')
    expect(inviteProblem({ email: 'adult@example.invalid', reason: ' ' })).toContain('reason')
    expect(inviteProblem({ email: 'adult@example.invalid', reason: 'Turned 18' })).toBeNull()
  })
})

describe('someone who has just become an adult', () => {
  beforeEach(() => signIn('Graduate'))

  it('answers for themselves before the portal opens, with nothing chosen for them', () => {
    const page = gate(asked())
    expect(page).toContain('Your record is yours now')
    expect(page).not.toContain('The portal')
    expect(page).not.toContain('checked=""')
  })

  it.each(['not_asked', 'given'] as const)('sees the portal when the answer is %s', (status) => {
    expect(gate(asked({ status }))).toBe('The portal')
  })

  it.each(['System Admin', 'Selected graduate facilitator'])('is not asked of a %s looking at the portal', (role) => {
    signInSession({ memberId: 'm-1', accountId: 'a-1', name: 'Amani Test', initials: 'AT', role, scope: [], activeGrantId: 'g-1' })
    expect(gate(asked())).toBe('The portal')
  })

  it('must answer everything and agree to what the portal needs', () => {
    expect(consentProblem(asked(), { programme_records: 'granted' })).toContain('every question')
    expect(consentProblem(asked(), { programme_records: 'declined', public_stories: 'granted' })).toContain('required')
    const answers = { programme_records: 'granted', public_stories: 'declined' } as const
    expect(consentProblem(asked(), answers)).toBeNull()
    expect(consentInput(asked(), answers, ' Hi ')).toEqual({
      policy_version: 'v1',
      note: 'Hi',
      answers: [{ purpose: 'programme_records', action: 'granted' }, { purpose: 'public_stories', action: 'declined' }],
    })
  })
})
