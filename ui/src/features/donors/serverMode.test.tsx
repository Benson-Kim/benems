import type { ReactElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { canAccessPage } from '@/lib/permissions'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { stubServer } from '@/lib/testServer'
import { createDonorsApi } from './api/donorsApi'
import { donorsKeys } from './api/keys'
import type { Donor, DonorOverview, FigureSet, Snapshot, SponsorshipCard, SponsorshipOffer, SponsorshipPolicy } from './api/types'
import { DonorOverviewPage, DonorRecordPage, DonorsPage, OwnSponsorshipPage, SponsorshipPoliciesPage } from './index'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const WHEN = '2026-01-01T00:00:00Z'
const HIDDEN = 'Fewer than 5'

const aDonor = (change: Partial<Donor> = {}): Donor => ({
  id: 'd-1', version: 3, partner_code: 'DNR-ABC234', display_name: 'Example Foundation', partner_kind: 'foundation', contact_email: '', phone: '', country_code: 'KE', billing_address: '', notes: 'Prefers letters', allow_named_sponsorship: false, sponsorship_policy_id: null, archived_at: null, archive_reason: '', created_at: WHEN, updated_at: WHEN, ...change,
})
const figures: FigureSet = {
  title: 'College support', coverage: 'Everyone supported.', definition_version: '1', as_of: WHEN, published_at: null,
  total: { label: 'Total', value: 10, text: '10' },
  tables: [{ key: 'county', title: 'By county', definition: '', cells: [{ label: 'Nairobi', value: 10, text: '10' }, { label: 'Turkana', value: null, text: HIDDEN }] }],
}
const aSnapshot = (change: Partial<Snapshot> = {}): Snapshot => ({
  id: 's-1', status: 'draft', prepared_by_id: 'a-2', published_by_id: null, expires_at: WHEN, figures: { ...figures, id: 's-1', funded_programme_id: 'p-1' }, ...change,
})
const aCard = (change: Partial<SponsorshipCard> = {}): SponsorshipCard => ({
  id: 'c-1', beneficiary_id: 'b-1', status: 'waiting_for_approval', agreed_fields: ['first_name'], display_first_name: 'Zawadi', programme_stage_label: '', approved_narrative: '', prepared_by_id: 'a-2', approved_by_id: null, published_at: null, revoked_at: null, created_at: WHEN, ...change,
})
const aPolicy = (change: Partial<SponsorshipPolicy> = {}): SponsorshipPolicy => ({
  id: 'n-1', code: 'NS-1', label: 'Adults only', dpia_reference_code: 'IMPACT-7', legal_basis_summary: 'Your own consent.', allowed_fields: ['first_name'], status: 'proposed', proposed_by_id: 'a-2', approved_by_id: null, approved_at: null, revoked_at: null, created_at: WHEN, ...change,
})
const anOffer = (change: Partial<SponsorshipOffer> = {}): SponsorshipOffer => ({
  donor_id: 'd-1', donor_name: 'Example Foundation', policy_id: 'n-1', legal_basis_summary: 'Your own consent.', allowed_fields: ['first_name', 'narrative'], can_agree: true, is_live: false, answer: null, ...change,
})
const answered = (consent_action: 'GRANTED' | 'REVOKED'): SponsorshipOffer['answer'] => ({
  id: 'x-1', donor_id: 'd-1', policy_id: 'n-1', consent_action, fields: ['first_name'], note: '', expires_at: consent_action === 'GRANTED' ? '2099-01-01T00:00:00Z' : null, created_at: WHEN, ended_by_staff: false,
})
const anOverview = (change: Partial<DonorOverview> = {}): DonorOverview => ({
  partner_code: 'DNR-ABC234', display_name: 'Example Foundation', smallest_group: 5,
  programmes: [{ id: 'p-1', programme_kind: 'programme_event', programme_public_title: 'College support', currency: 'USD', committed_minor: 150000, active_from: '2026-01-01', active_until: null, milestones: [{ id: 'm-1', title: 'Fees paid', summary: '', due_on: null, reached_on: '2026-02-01' }] }],
  impact: [{ ...figures, id: 's-1', funded_programme_id: 'p-1' }], public_figures: [], reports: [{ id: 'r-1', file_name: 'Year one', created_at: WHEN }], allow_named_sponsorship: false, sponsorship_cards: [], ...change,
})
const pageOf = <T,>(...items: T[]) => ({ pages: [{ items, next_cursor: null, smallest_group: 5 }], pageParams: [null] })

type Fill = (client: QueryClient, keys: ReturnType<typeof donorsKeys>) => void

const OUTSIDERS = ['Donor partner', 'Graduate']
const signIn = (role: string) =>
  signInSession({ memberId: 'm-1', accountId: 'a-1', name: 'Amani Test', initials: 'AT', role, scope: OUTSIDERS.includes(role) ? [] : [{ kind: 'ORGANIZATION' }], activeGrantId: 'g-1' })

function render(element: ReactElement, fill: Fill, path = '/', address = '/') {
  const client = new QueryClient()
  fill(client, donorsKeys(signedInUser))
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[address]}>
        <Routes>
          <Route path={path} element={element} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function record(donor: Donor, more: Fill = () => undefined) {
  const fill: Fill = (client, keys) => {
    client.setQueryData(keys.one('d-1'), donor)
    client.setQueryData(keys.programmes('d-1'), [])
    client.setQueryData(keys.snapshots('d-1'), pageOf())
    client.setQueryData(keys.adults('d-1'), [])
    client.setQueryData(keys.cards('d-1'), pageOf())
    more(client, keys)
  }
  return render(<DonorRecordPage />, fill, '/donors/:donorId', '/donors/d-1')
}

beforeEach(() => {
  stubMemoryStorage()
  signIn('Leadership coordinator')
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('who may open what', () => {
  it('opens a donor nothing but their own page and conversations', () => {
    const donor = { role: 'Donor partner' }
    expect(canAccessPage(donor, 'Donor portal', '/donor')).toBe(true)
    expect(canAccessPage(donor, 'Conversations', '/chat')).toBe(true)
    expect(canAccessPage(donor, 'Conversations', '/chat/reports')).toBe(false)
    for (const [section, href] of [['Dashboard', '/'], ['Donors', '/donors'], ['Beneficiaries', '/beneficiaries'], ['Education', '/education'], ['Team', '/team'], ['Reports', '/reports'], ['My portal', '/my/sponsors']])
      expect(canAccessPage(donor, section, href)).toBe(false)
  })

  it('keeps the donor page from staff, also from a system admin', () => {
    for (const role of ['System Admin', 'Leadership coordinator']) expect(canAccessPage({ role }, 'Donor portal', '/donor')).toBe(false)
  })

  it('opens policies to custodians and donor records to donor staff', () => {
    expect(canAccessPage({ role: 'Safeguarding focal point' }, 'Donors', '/sponsorship-policies')).toBe(true)
    expect(canAccessPage({ role: 'Safeguarding focal point' }, 'Donors', '/donors')).toBe(false)
    expect(canAccessPage({ role: 'Records steward' }, 'Donors', '/donors')).toBe(true)
  })
})

describe('the page of a donor', () => {
  const show = (overview: DonorOverview) => {
    signIn('Donor partner')
    return render(<DonorOverviewPage />, (client, keys) => client.setQueryData(keys.overview, overview))
  }

  it('shows progress, figures and reports, and marks what is hidden', () => {
    const page = show(anOverview())
    expect(page).toContain('Fees paid')
    expect(page).toContain('Reached')
    expect(page).toContain(HIDDEN)
    expect(page).toContain('A group smaller than 5 is hidden')
    expect(page).toContain('Year one')
    expect(page).toContain('href="/chat"')
    expect(page).not.toContain('share their story')
  })

  it('shows the cards of adults only when named sponsorship is on', () => {
    const page = show(anOverview({ allow_named_sponsorship: true, sponsorship_cards: [{ id: 'c-1', display_first_name: 'Zawadi', programme_stage_label: 'College', approved_narrative: '', published_at: WHEN }] }))
    expect(page).toContain('Zawadi')
    expect(show(anOverview({ allow_named_sponsorship: true }))).toContain('Nobody has agreed')
  })
})

describe('donor records', () => {
  it('lets only those who manage donors add one', () => {
    const fill: Fill = (client, keys) => client.setQueryData(keys.list, pageOf(aDonor()))
    expect(render(<DonorsPage />, fill)).toContain('Add a donor')
    signIn('Records steward')
    const page = render(<DonorsPage />, fill)
    expect(page).toContain('href="/donors/d-1"')
    expect(page).not.toContain('Add a donor')
  })

  it('asks for a second person to publish figures', () => {
    const show = (snapshot: Snapshot) => record(aDonor(), (client, keys) => client.setQueryData(keys.snapshots('d-1'), pageOf(snapshot)))
    expect(show(aSnapshot())).toContain('>Publish<')
    expect(show(aSnapshot({ prepared_by_id: 'a-1' }))).not.toContain('>Publish<')
    expect(show(aSnapshot({ prepared_by_id: 'a-1' }))).toContain('Someone else has to publish')
    expect(show(aSnapshot({ status: 'published' }))).not.toMatch(/>Publish<|>Discard</)
    signIn('Records steward')
    expect(show(aSnapshot())).not.toContain('>Publish<')
  })

  it('asks for a second person to approve a card, and shows cards only under a policy', () => {
    const show = (card: SponsorshipCard, isOn = true) => record(aDonor({ allow_named_sponsorship: isOn }), (client, keys) => client.setQueryData(keys.cards('d-1'), pageOf(card)))
    expect(show(aCard())).toContain('>Approve<')
    expect(show(aCard({ agreed_fields: ['programme_stage', 'narrative'] }))).toContain('Agreed to share: stage in the programme, a story.')
    expect(show(aCard({ prepared_by_id: 'a-1' }))).not.toContain('>Approve<')
    expect(show(aCard({ status: 'withdrawn' }))).not.toMatch(/>Approve<|>Withdraw</)
    expect(show(aCard(), false)).not.toContain('Zawadi')
  })

  it('lets staff end a consent for someone who asked', () => {
    const adult = { beneficiary_id: 'b-1', kh_code: 'KH-1', full_name: 'Zawadi Example', granted_fields: ['first_name' as const], expires_at: '2099-01-01T00:00:00Z' }
    const show = (is_live: boolean, isOn = true) => record(aDonor({ allow_named_sponsorship: isOn }), (client, keys) => client.setQueryData(keys.adults('d-1'), [{ ...adult, is_live }]))
    expect(show(true)).toContain('End consent of Zawadi Example')
    expect(show(true)).toContain('Agreed to share: first name.')
    expect(show(true)).toContain('Prepare a card')
    expect(show(false)).toContain('End consent of Zawadi Example')
    expect(show(false)).toContain('Not in effect now')
    expect(show(false)).not.toContain('Prepare a card')
    expect(show(false, false)).toContain('End consent of Zawadi Example')
  })

  it('leaves a closed donor to be read', () => {
    const page = record(aDonor({ archived_at: WHEN, archive_reason: 'Moved on' }))
    expect(page).toContain('Moved on')
    expect(page).not.toMatch(/>Change<|Add a programme|Prepare a draft/)
  })

  it('needs another custodian to approve a policy', () => {
    const show = (policy: SponsorshipPolicy) => render(<SponsorshipPoliciesPage />, (client, keys) => client.setQueryData(keys.policies, pageOf(policy)))
    expect(show(aPolicy())).not.toMatch(/>Approve<|Propose a policy/)
    signIn('Safeguarding focal point')
    expect(show(aPolicy())).toContain('>Approve<')
    expect(show(aPolicy({ proposed_by_id: 'a-1' }))).not.toContain('>Approve<')
    expect(show(aPolicy({ status: 'ended' }))).not.toContain('>End policy<')
  })
})

describe('what an adult decides', () => {
  const show = (offer: SponsorshipOffer) => {
    signIn('Graduate')
    return render(<OwnSponsorshipPage />, (client, keys) => client.setQueryData(keys.offers, [offer]))
  }

  it('starts with nothing chosen and says they need not agree', () => {
    const page = show(anOffer())
    expect(page).toContain('You do not have to agree')
    expect(page).toContain('I agree')
    expect(page).not.toContain('checked=""')
  })

  it('always offers a way out of an answer that may be in effect', () => {
    expect(show(anOffer({ is_live: true, answer: answered('GRANTED') }))).toContain('Stop sharing')
    expect(show(anOffer({ can_agree: false, policy_id: null, answer: answered('GRANTED') }))).toContain('Stop sharing')
  })

  it('lets someone take back an answer they gave under an earlier policy, or answer the new one', () => {
    const page = show(anOffer({ policy_id: 'n-2', answer: answered('GRANTED') }))
    expect(page).toContain('not in effect now')
    expect(page).toContain('Stop sharing')
    expect(page).toContain('I agree')
  })

  it('lets someone agree again after they stopped', () => {
    const page = show(anOffer({ answer: answered('REVOKED') }))
    expect(page).toContain('I agree')
    expect(page).not.toMatch(/Stop sharing|Staff ended/)
  })

  it('says so when staff ended the answer', () => {
    const ended = answered('REVOKED')
    expect(show(anOffer({ answer: ended && { ...ended, ended_by_staff: true } }))).toContain('Staff ended this on')
  })
})

describe('what is sent', () => {
  it('puts a key on every write and the version on a changed donor', async () => {
    const sent = stubServer({
      'PATCH /donors/d-1': { body: aDonor() },
      'POST /donors/d-1/impact-snapshots/s-1/publish': { body: aSnapshot() },
      'POST /portal/sponsorship-consents/revoke': { body: answered('REVOKED') },
      'GET /finance/pools?limit=100': { body: { items: [{ id: 'f-1', name: 'Fees' }] } },
      'GET /events?limit=100': { body: { items: [{ id: 'e-1', title: 'Trip' }], next_cursor: 'more' } },
      'GET /events?limit=100&cursor=more': { body: { items: [{ id: 'e-2', title: 'Retreat' }], next_cursor: null } },
      'GET /scholarship-cycles?limit=100': { body: { items: [{ id: 'y-1', label: 'College 2026' }] } },
      'GET /donors/named-sponsorship-policies?limit=100': { body: { items: [aPolicy({ id: 'n-9', status: 'ended' })], next_cursor: 'older' } },
      'GET /donors/named-sponsorship-policies?limit=100&cursor=older': { body: { items: [aPolicy({ id: 'n-1', status: 'in_force' })] } },
    })
    const api = createDonorsApi('/api/v1')
    await api.updateDonor('d-1', { notes: '' }, { key: 'k-1', version: 3 })
    await api.publishSnapshot('d-1', 's-1', { key: 'k-2' })
    await api.revokeConsent('d-1', { key: 'k-3' })
    expect(sent.map(({ body, ifMatch, key }) => ({ body, ifMatch, key }))).toEqual([
      { body: { notes: '' }, ifMatch: '"3"', key: 'k-1' },
      { body: {}, ifMatch: null, key: 'k-2' },
      { body: { donor_id: 'd-1' }, ifMatch: null, key: 'k-3' },
    ])
    expect(await api.listChoices('fund_pool')).toEqual([{ id: 'f-1', name: 'Fees' }])
    expect(await api.listChoices('programme_event')).toEqual([
      { id: 'e-1', name: 'Trip' },
      { id: 'e-2', name: 'Retreat' },
    ])
    expect(await api.listChoices('scholarship_cycle')).toEqual([{ id: 'y-1', name: 'College 2026' }])
    expect((await api.listPoliciesInForce()).map(({ id }) => id)).toEqual(['n-1'])
  })
})
