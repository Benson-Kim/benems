import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { orgTodayIso } from '@/lib/dates'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { NotFoundError } from '@/lib/storeTypes'
import { stubServer } from '@/lib/testServer'
import { stubMemoryStorage } from '@/lib/testStorage'
import { workspacesKeys } from './api/keys'
import type { SchoolCalendar, SchoolWindow } from './api/types'
import { createWorkspacesApi } from './api/workspacesApi'
import { VisitDrawer } from './components/VisitDrawer'
import { instantOf, monthAfter, periodOf } from './model/calendar'

vi.mock('@/components/ui/SidePanel', () => ({ SidePanel: ({ children }: { children: ReactNode }) => <section>{children}</section> }))

const month = monthAfter(orgTodayIso().slice(0, 7), 1)
const day = `${month}-10`
const at = (from: string, to: string, on = day) => ({ starts_at: instantOf(on, from), ends_at: instantOf(on, to) })
const aVisit = (change: Partial<SchoolWindow> = {}): SchoolWindow => ({ id: 'v-1', version: 4, workspace_id: 'w-1', school_id: 's-1', title: 'Reading day', note: '', state: 'planned', ...at('09:00', '12:00'), ...change })

interface Found {
  now?: SchoolWindow
  calendar?: SchoolCalendar | 'failed'
  isGone?: boolean
}

function drawer(visit: SchoolWindow | undefined, { now, calendar, isGone }: Found = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  const keys = workspacesKeys(signedInUser)
  const fail = (queryKey: readonly unknown[], error: Error) => client.getQueryCache().build(client, { queryKey }).setState({ status: 'error', error })
  const read = keys.calendar('s-1', periodOf((visit ?? aVisit()).starts_at.slice(0, 7)))
  if (now) client.setQueryData(keys.window('v-1'), now)
  if (isGone) fail(keys.window('v-1'), new NotFoundError())
  if (calendar === 'failed') fail(read, new Error('offline'))
  else if (calendar) client.setQueryData(read, calendar)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <VisitDrawer schoolId="s-1" workspaceId="w-1" visit={visit} onClose={() => undefined} onSaved={() => undefined} />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ memberId: 'm-1', accountId: 'a-1', name: 'Amani Test', initials: 'AT', role: 'Committee member', scope: [], activeGrantId: 'g-1' })
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('the form of a school visit', () => {
  it('starts from the newest version of the visit', () => {
    const html = drawer(aVisit(), { now: aVisit({ version: 5, title: 'Clinic day' }) })
    expect(html).toContain('Clinic day')
    expect(html).not.toContain('Reading day')
  })

  it.each([
    ['cancelled', { now: aVisit({ version: 5, state: 'cancelled' }) }, 'Somebody cancelled this visit'],
    ['no longer open', { isGone: true }, 'This visit is no longer open to you'],
  ])('is closed when the visit is %s', (_, found, words) => {
    const html = drawer(aVisit(), found)
    expect(html).toContain(words)
    expect(html).not.toContain('What it is for')
  })

  it('says when the school is busy, without the visit itself', () => {
    const calendar = { items: [aVisit()], busy: [at('11:00', '13:00')] }
    expect(drawer(aVisit(), { calendar })).toContain('The school is already busy then: ')
    expect(drawer(aVisit(), { calendar })).not.toContain('Reading day, ')
    expect(drawer(aVisit(), { calendar: { items: [aVisit()], busy: [] } })).not.toContain('busy then')
  })

  it('does not stay silent when that is not known', () => {
    expect(drawer(aVisit())).toContain('Checking whether the school is busy then…')
    expect(drawer(aVisit(), { calendar: 'failed' })).toContain('It could not be checked whether the school is busy then.')
    expect(drawer(undefined)).not.toContain('busy then')
  })

  it('warns about a day that has passed and an end on another day', () => {
    expect(drawer(aVisit(at('09:00', '12:00', '2020-05-04')))).toContain('This day has passed.')
    const long = drawer(aVisit({ ends_at: instantOf(`${month}-12`, '12:00') }))
    expect(long).toContain('This visit ends on 12 ')
    expect(long).not.toContain('This day has passed.')
  })

  it('reads one visit by its id', async () => {
    const sent = stubServer({ 'GET /coordination/windows/v-1': { body: aVisit() } })
    await expect(createWorkspacesApi('/api/v1').getWindow('v-1')).resolves.toMatchObject({ version: 4 })
    expect(sent).toHaveLength(1)
  })
})
