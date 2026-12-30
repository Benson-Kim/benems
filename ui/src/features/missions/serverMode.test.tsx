import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DutyScope } from '@/lib/missionTypes'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { NotFoundError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import { missionsKeys } from './api/keys'
import { EventPage, EventsPage, MissionPage, MissionsPage, RetreatDayPage, RetreatSessionPage } from './index'
import { aBooking, aCount, aDay, aMission, anAttendance, anEvent, aSession } from './testRecords'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const oneEvent: DutyScope[] = [{ kind: 'EVENT', eventId: 'mission-1' }]
const signIn = (role: string, scope: DutyScope[]) => signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role, scope })
const listOf = <T,>(...items: T[]) => ({ pages: [{ items, next_cursor: null }], pageParams: [null] })

function render(link: string, fill: (client: QueryClient, keys: ReturnType<typeof missionsKeys>) => void = () => undefined) {
  const client = new QueryClient()
  fill(client, missionsKeys(signedInUser.sessionEpoch))
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[link]}>
        <Routes>
          <Route path="/missions" element={<MissionsPage />} />
          <Route path="/missions/:missionId" element={<MissionPage />} />
          <Route path="/events" element={<EventsPage />} />
          <Route path="/events/:eventId" element={<EventPage />} />
          <Route path="/retreat-days/:dayId" element={<RetreatDayPage />} />
          <Route path="/retreat-sessions/:sessionId" element={<RetreatSessionPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const withTrip = (change = {}) => (client: QueryClient, keys: ReturnType<typeof missionsKeys>) => client.setQueryData(keys.mission('mission-1'), aMission(change))

beforeEach(() => {
  stubMemoryStorage()
  signIn('System Admin', org)
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('the lists', () => {
  it('show none of the browser’s own records', () => {
    const pages = render('/missions') + render('/events')
    expect(pages).toContain('Mission trips')
    expect(pages).not.toMatch(/Kaaga|Meru|MT-2027|Harambee 20/)
  })

  it('offer a new trip or event only to somebody who covers the whole organization', () => {
    expect(render('/missions')).toContain('New mission trip')
    signIn('Mission coordinator', oneEvent)
    expect(render('/missions')).not.toContain('New mission trip')
    expect(render('/events')).not.toContain('New event')
  })
})

describe('the page of a mission trip', () => {
  it('shows the plan, its readiness and the steps the server offers', () => {
    const page = render('/missions/mission-1', withTrip())
    expect(page).toContain('Mission trip 2028')
    expect(page).toContain('Review required')
    expect(page).toContain('Mark as planned')
    expect(page).toContain('Operations pack')
  })

  it('leaves out what is planned under it for somebody who was given the trip alone', () => {
    const page = render('/missions/mission-1', withTrip({ plan: null, can_reschedule: false, can_export: false }))
    expect(page).not.toMatch(/School visits|Retreat|Approvals|Schedule|Operations pack|Activities/)
    expect(page).toContain('Budget')
  })

  it('falls back to the plan for a section this person does not have', () => {
    expect(render('/missions/mission-1?view=packs', withTrip({ can_export: false }))).toContain('Occurrence code')
  })

  it('offers a decision only where this person may take it', () => {
    const approvals = aMission().plan!.approvals.map((one) => ({ ...one, can_decide: one.category === 'SAFEGUARDING' }))
    const page = render('/missions/mission-1?view=approvals', withTrip({ plan: { ...aMission().plan!, approvals } }))
    expect(page.match(/>Decide</g)).toHaveLength(1)
    expect(page).toContain('A retreat day has no sessions.')
  })

  it('offers no rescheduling once the trip is under way', () => {
    expect(render('/missions/mission-1?view=schedule', withTrip())).toContain('Reschedule')
    expect(render('/missions/mission-1?view=schedule', withTrip({ phase: 'IN_PROGRESS' }))).not.toContain('Reschedule<')
  })

  it('keeps nothing on screen once the trip is closed to this person', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const keys = missionsKeys(signedInUser.sessionEpoch)
    client.setQueryData(keys.mission('mission-1'), aMission())
    await client.fetchQuery({ queryKey: keys.mission('mission-1'), queryFn: () => Promise.reject(new NotFoundError()) }).catch(() => undefined)
    const page = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/missions/mission-1']}>
          <Routes>
            <Route path="/missions/:missionId" element={<MissionPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(page).toContain('no longer open to you')
    expect(page).not.toContain('Mission trip 2028')
  })
})

describe('the money of an event', () => {
  const id = '66666666-7777-4888-8999-aaaaaaaaaaaa'
  const showing = (change = {}) => (client: QueryClient, keys: ReturnType<typeof missionsKeys>) => {
    client.setQueryData(keys.mission(id), aMission({ id, ...change }))
    client.setQueryData(keys.event(id), anEvent({ id, ...change }))
  }
  const places = [`/missions/${id}?view=budget`, `/missions/${id}?view=allocations`, `/events/${id}`]
  const archived = { archived_at: '2028-07-01T00:00:00Z' }

  it.each(places)('can be planned at %s until the event is archived', (place) => {
    signIn('Mission coordinator', [{ kind: 'EVENT', eventId: id }])
    const offers = /<\/svg>(Budget line|Allocation)<\/button>/
    expect(render(place, showing())).toMatch(offers)
    expect(render(place, showing(archived))).not.toMatch(offers)
  })

  it.each(places)('is kept from somebody who only travels along at %s', (place) => {
    signIn('Mission team member', [{ kind: 'EVENT', eventId: id }])
    expect(render(place, showing())).toContain('can see an event')
  })
})

describe('a retreat day given on its own', () => {
  const page = (change = {}) =>
    render('/retreat-days/day-1', (client, keys) => {
      client.setQueryData(keys.day('day-1'), aDay(1, change))
      client.setQueryData(keys.sessions('day-1'), { items: [aSession()] })
      client.setQueryData(keys.attendance('day-1'), listOf(anAttendance()))
      client.setQueryData(keys.counts('day-1'), listOf(aCount()))
      client.setQueryData(keys.assignments('retreat-1', 'day-1'), listOf(aBooking()))
    })

  it('shows its sessions, volunteers, attendance and counts, and never a student', () => {
    const shown = page()
    for (const text of ['Opening', '09:00 to 10:30', 'Amani Test', 'Kaaga Boys', 'Record attendance']) expect(shown).toContain(text)
    expect(shown).toContain('Students appear only as a number')
  })

  it('lets somebody who only records attendance record it, and nothing else', () => {
    const shown = page({ can_edit: false, can_plan_counts: false })
    expect(shown).toContain('Record attendance')
    expect(shown).not.toMatch(/Edit day|Add session|Add school/)
  })

  it('takes no changes once it is over, except attendance', () => {
    const shown = page({ state: 'COMPLETED' })
    expect(shown).toContain('Record attendance')
    expect(shown).not.toMatch(/Edit day|Add session|Add school/)
  })
})

describe('a session given on its own', () => {
  const page = (session = aSession()) => render('/retreat-sessions/session-1', (client, keys) => client.setQueryData(keys.session('session-1'), session))
  const { day, retreat } = aSession()

  it('shows when and where it takes place', () => {
    const shown = page()
    for (const text of ['Opening', '09:00 to 10:30', 'Hall', 'Planned']) expect(shown).toContain(text)
    expect(shown).not.toMatch(/cancelled/i)
  })

  it.each([
    ['its day', aSession({ day: { ...day, state: 'CANCELLED' } }), 'Day 1 is cancelled'],
    ['the retreat', aSession({ retreat: { ...retreat, phase: 'CANCELLED' } }), 'The retreat is cancelled'],
  ])('is not shown as planned when %s is cancelled', (_what, session, reason) => {
    const shown = page(session)
    expect(shown).toContain(`${reason}, so this session does not take place.`)
    expect(shown).not.toContain('Planned')
  })
})

describe('a trip under way', () => {
  const page = (change = {}) => render('/missions/mission-1', withTrip({ phase: 'IN_PROGRESS', allowed_commands: ['CANCEL'], ...change }))

  it('says from which day it can be completed while that is not offered', () => {
    expect(page()).toContain('This trip can be completed from 14 Jul 2028, its last day.')
    expect(page()).not.toContain('>Complete<')
  })

  it('says nothing of it once it is offered, or to somebody who cannot do it', () => {
    expect(page({ allowed_commands: ['COMPLETE', 'CANCEL'] })).not.toContain('can be completed from')
    expect(page({ allowed_commands: [] })).not.toContain('can be completed from')
    expect(page({ allowed_commands: [], can_edit: false })).not.toContain('can be completed from')
    expect(page({ allowed_commands: [], archived_at: '2028-07-05T08:00:00Z' })).not.toContain('can be completed from')
  })
})

describe('the page of an event', () => {
  it('sends a mission trip to its own page', () => {
    const page = render('/events/mission-1', (client, keys) => client.setQueryData(keys.event('mission-1'), anEvent({ id: 'mission-1', type: 'MISSION_TRIP', title: 'Only a redirect' })))
    expect(page).not.toContain('Only a redirect')
  })
  it('keeps the outcome open after the event is over', () => {
    const page = render('/events/event-1', (client, keys) => client.setQueryData(keys.event('event-1'), anEvent({ phase: 'COMPLETED', allowed_commands: [] })))
    expect(page).toContain('Record the outcome')
    expect(page).not.toContain('Add person')
  })
})
