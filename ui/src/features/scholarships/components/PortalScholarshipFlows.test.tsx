import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetMockData } from '@/lib/mockStore'
import { portalGraduates } from '@/lib/portal'
import { setViewAs } from '@/lib/session'
import { teamMemberStore } from '@/lib/teamMembers'
import { stubMemoryStorage } from '@/lib/testStorage'
import { scholarshipKeys } from '../api/keys'
import type { PortalPage } from '../api/types'
import type { MinePages } from '../hooks/usePortalScholarships'
import { PortalApplications, PortalAwards } from '../index'
import { aPortalApplication } from '../testCases'
import { AwardHistory } from './PortalAwardHistoryDrawer'

const OWNER = 'KH-0430'
const cycle = { id: 'cycle-2', label: 'PSS 2027', opens_on: null, closes_on: null }

function render(page: Partial<PortalPage>, Page = PortalApplications) {
  const client = new QueryClient()
  for (const graduate of portalGraduates()) {
    const data: MinePages = {
      pages: [{ items: [], next_cursor: null, graduates: [graduate], open_cycles: [cycle], is_preview: false, ...page }],
      pageParams: [null],
    }
    client.setQueryData(scholarshipKeys.mine(graduate.id), data)
  }
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Page />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const buttons = (html: string) => [...html.matchAll(/<button([^>]*)>([^<]*)<\/button>/g)].map(([, attributes, label]) => ({ label, isDisabled: attributes.includes('disabled=""') }))
const WRITES = ['Start an application', 'Change', 'Send', 'Withdraw']
const writesOn = (html: string) => buttons(html).filter((b) => WRITES.includes(b.label) && !b.isDisabled).map((b) => b.label)

beforeEach(() => {
  stubMemoryStorage()
  setViewAs(null)
  resetMockData()
})

afterEach(() => {
  setViewAs(null)
  vi.unstubAllGlobals()
})

describe('staff previewing the page', () => {
  it('see that it is read-only and find nothing to change it with', () => {
    const html = render({ items: [aPortalApplication()], is_preview: true })
    expect(html).toContain('You are previewing this portal. It is read-only')
    expect(writesOn(html)).toEqual([])
  })
})

describe('the graduate who owns the page', () => {
  beforeEach(() => {
    const member = teamMemberStore.get('TM-04')
    if (!member) throw new Error('TM-04 missing from the seed')
    teamMemberStore.update('TM-04', member.version, { graduateId: OWNER })
    setViewAs({ role: 'Graduate', scope: [] })
  })

  it('can start, change, send and withdraw a draft', () => {
    const html = render({ items: [aPortalApplication()] })
    expect(html).not.toContain('previewing')
    expect(writesOn(html)).toEqual(WRITES)
  })

  it('can only withdraw what has been sent, and nothing once it is decided', () => {
    const inState = (state: 'UNDER_REVIEW' | 'APPROVED') => writesOn(render({ items: [aPortalApplication({ state })], open_cycles: [] }))
    expect(inState('UNDER_REVIEW')).toEqual(['Withdraw'])
    expect(inState('APPROVED')).toEqual([])
  })

  it('reads what KenyaHELP asked for', () => {
    const html = render({ items: [aPortalApplication({ state: 'NEEDS_INFORMATION', information_request: 'Send your fee statement' })] })
    expect(html).toContain('KenyaHELP asked: Send your fee statement')
    expect(writesOn(html)).toContain('Change')
  })

  it('cannot start a second application in the same cycle', () => {
    const html = render({ items: [aPortalApplication({ cycle_id: cycle.id })] })
    expect(writesOn(html)).not.toContain('Start an application')
    expect(html).toContain('no open scholarship cycle you have not applied to yet')
  })

  it('sees an award’s dates and amount on the awards page', () => {
    const award = { state: 'ACTIVE' as const, starts_on: '2026-09-01', ends_on: null, amount_minor: 4_500_050, currency: 'KES', conditions: 'Keep passing.' }
    const html = render({ items: [aPortalApplication({ state: 'APPROVED', award })] }, PortalAwards)
    expect(html).toContain('KES 45,000.50')
    expect(html).toContain('end not set')
  })
})

describe('award history', () => {
  it('reads oldest first, and says so when there is no award', () => {
    const award = { state: 'ACTIVE' as const, starts_on: null, ends_on: null, amount_minor: null, currency: '', conditions: '' }
    const steps = [
      { sequence: 1, action: 'CREATE' as const, state: 'PENDING_ACTIVATION' as const, at: '2026-03-01T08:00:00Z' },
      { sequence: 2, action: 'ACTIVATE' as const, state: 'ACTIVE' as const, at: '2026-09-01T08:00:00Z' },
    ]
    const html = renderToStaticMarkup(<AwardHistory steps={steps} award={award} />)
    expect(html.indexOf('Created')).toBeLessThan(html.indexOf('Activated'))
    expect(renderToStaticMarkup(<AwardHistory steps={[]} award={null} />)).toContain('There is no award on this application yet')
  })
})
