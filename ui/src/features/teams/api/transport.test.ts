import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DutyScope } from '@/lib/missionTypes'
import { signInSession, signOutSession } from '@/lib/session'
import { ConflictError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import { createTeamsApi } from './teamsApi'

const BASE = 'https://app.test/api/v1'
const ID = '11111111-2222-4333-8444-555555555555'
const api = createTeamsApi(BASE)

function stubFetch(status = 200, ...bodies: unknown[]) {
  const calls: { url: string; init: RequestInit }[] = []
  vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'a'.repeat(32)}` })
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    calls.push({ url: String(url).replace(BASE, ''), init: init ?? {} })
    const body = bodies[Math.min(calls.length, bodies.length) - 1] ?? {}
    return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  return calls
}
const header = (init: RequestInit, name: string) => new Headers(init.headers).get(name)

const signIn = (role: string, scope: DutyScope[]) => signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role, scope })

beforeEach(() => {
  stubMemoryStorage()
})
afterEach(() => {
  signOutSession()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('changes sent to the server', () => {
  const options = { key: 'intent-1', version: 3 }
  const handover = { to_member_id: 'm2', until_date: '2026-12-31' }
  const step = { command: 'BLOCK' as const, reason: 'Waiting' }
  const cases: [string, () => Promise<unknown>, string, unknown][] = [
    ['updateMember', () => api.updateMember(ID, { county: 'Kiambu' }, options), `PATCH /team-members/${ID}`, { county: 'Kiambu' }],
    ['archiveMember', () => api.archiveMember(ID, 'Moved', options), `POST /team-members/${ID}/archive`, { reason: 'Moved' }],
    ['restoreMember', () => api.restoreMember(ID, options), `POST /team-members/${ID}/restore`, null],
    ['deleteMember', () => api.deleteMember(ID, options), `DELETE /team-members/${ID}`, null],
    ['linkAccount', () => api.linkAccount(ID, 'u1', options), `POST /team-members/${ID}/account-link`, { user_id: 'u1' }],
    ['unlinkAccount', () => api.unlinkAccount(ID, options), `DELETE /team-members/${ID}/account-link`, null],
    ['updateDuty', () => api.updateDuty(ID, { until_date: null }, options), `PATCH /duties/${ID}`, { until_date: null }],
    ['handOverDuty', () => api.handOverDuty(ID, handover, options), `POST /duties/${ID}/handover`, handover],
    ['updateTask', () => api.updateTask(ID, { title: 'New' }, options), `PATCH /tasks/${ID}`, { title: 'New' }],
    ['moveTask', () => api.moveTask(ID, step, options), `POST /tasks/${ID}/transition`, step],
    ['archiveTask', () => api.archiveTask(ID, 'Done with', options), `POST /tasks/${ID}/archive`, { reason: 'Done with' }],
    ['restoreTask', () => api.restoreTask(ID, options), `POST /tasks/${ID}/restore`, null],
  ]
  it.each(cases)('%s names the version it was made against and carries one key', async (_name, send, request, body) => {
    const calls = stubFetch()
    await send()
    const [{ url, init }] = calls
    expect(`${init.method} ${url}`).toBe(request)
    expect(header(init, 'If-Match')).toBe('"3"')
    expect(header(init, 'Idempotency-Key')).toBe('intent-1')
    expect(init.body ? (JSON.parse(String(init.body)) as unknown) : null).toEqual(body)
  })

  it('send no version for something new', async () => {
    const calls = stubFetch()
    await api.createDuty({ member_id: ID, duty: 'PSS', scope_type: 'ORGANIZATION', scope_id: null, from_date: null, until_date: null }, { key: 'k' })
    expect(header(calls[0].init, 'If-Match')).toBeNull()
    expect(header(calls[0].init, 'Idempotency-Key')).toBe('k')
  })

  it('come back as a conflict when the record moved on', async () => {
    stubFetch(412, { error: { code: 'stale_version', message: 'Changed.' } })
    await expect(api.restoreTask(ID, options)).rejects.toBeInstanceOf(ConflictError)
  })

  it('accept an empty answer', async () => {
    stubFetch(204)
    await expect(api.deleteMember(ID, options)).resolves.toBeUndefined()
  })
})

describe('reads', () => {
  const page = { items: [], next_cursor: null }

  it('leave out empty filters and escape what is typed', async () => {
    const calls = stubFetch(200, page)
    await api.listMembers({ search: ' a&archived=true ', status: '', role: 'Case Owner', archived: false, sort: 'name', volunteersOnly: true }, null)
    await api.listTasks({ search: '', show: 'OPEN', owner: '', mine: true, archived: false, sort: 'title' }, 'next')
    await api.listTasks({ search: '', show: 'OVERDUE', owner: ID, mine: false, archived: false, sort: 'title' }, null)
    await api.listTasks({ search: '', show: 'BLOCKED', owner: '', mine: false, archived: true, sort: 'title' }, null)
    await api.listDuties({ duty: 'PSS', scope: 'EVENT', period: '' }, null)
    expect(calls.map((call) => call.url)).toEqual([
      '/team-members?search=a%26archived%3Dtrue&volunteer_role=Case+Owner&volunteers_only=true&sort=name&limit=25',
      '/tasks?open_only=true&mine=true&sort=title&limit=25&cursor=next',
      `/tasks?overdue=true&owner_id=${ID}&sort=title&limit=25`,
      '/tasks?state=BLOCKED&archived=true&sort=title&limit=25',
      '/duties?duty=PSS&scope_type=EVENT&limit=25',
    ])
  })

  it('stop when the page no longer needs them', async () => {
    const signals: (AbortSignal | null | undefined)[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          signals.push(init?.signal)
          init?.signal?.addEventListener('abort', () => reject(new DOMException('Stopped', 'AbortError')))
        }),
    )
    const { signal, abort } = ((c) => ({ signal: c.signal, abort: () => c.abort() }))(new AbortController())
    const everyTask = { search: '', show: '', owner: '', mine: false, archived: false, sort: 'title' } as const
    const reads = [
      api.getSummary(signal),
      api.getMyMember(signal),
      api.getMember(ID, signal),
      api.listMembers({ search: '', status: '', role: '', archived: false, sort: 'name', volunteersOnly: false }, null, signal),
      api.listDuties({ duty: '', scope: '', period: '' }, null, signal),
      api.getDuty(ID, signal),
      api.listTasks(everyTask, null, signal),
      api.getTask(ID, signal),
      api.listTaskHistory(ID, null, signal),
      api.listMemberChoices('', signal),
      api.listPlaces('EVENT', null, signal),
    ]
    abort()
    const ended = await Promise.allSettled(reads)
    expect(ended.every((read) => read.status === 'rejected')).toBe(true)
    expect(signals).toHaveLength(reads.length)
    expect(signals.every((sent) => sent?.aborted)).toBe(true)
  })
})

describe('choices for the forms', () => {
  it('offer nobody who has left, and say when the list is cut short', async () => {
    const calls = stubFetch(200, { items: [{ id: 'a', name: 'A', status: 'Active' }, { id: 'b', name: 'B', status: 'Inactive' }], next_cursor: 'more' })
    expect(await api.listMemberChoices('am')).toEqual({ members: [{ id: 'a', name: 'A', status: 'Active' }], isPartial: true })
    expect(calls[0].url).toBe('/team-members?search=am&sort=name&limit=50')
  })

  it('read the whole register for someone it is open to', async () => {
    signIn('Access administrator', [{ kind: 'ORGANIZATION' }])
    const full = Array.from({ length: 100 }, (_, n) => ({ id: `s${n}`, name: `School ${n}` }))
    const calls = stubFetch(200, { items: full }, { items: [{ id: 'last', name: 'Last' }] })
    const { places, isPartial } = await api.listPlaces('SCHOOL', null)
    expect(places).toHaveLength(101)
    expect(isPartial).toBe(false)
    expect(calls.map((call) => call.url)).toEqual(['/scopes?kind=SCHOOL&offset=0&limit=100', '/scopes?kind=SCHOOL&offset=100&limit=100'])
  })

  describe('for everyone else', () => {
    const event = {
      id: 'g-event',
      scope_type: 'EVENT',
      scope_id: 'e1',
      scope_ref: 'Retreat',
      parent_event_id: null,
      parent_event_ref: '',
      include_descendants: false,
      revoked_at: null,
    }
    const session = { ...event, id: 'g-session', scope_type: 'RETREAT_SESSION', scope_id: 's1', scope_ref: 'Day one', parent_event_id: 'e1', parent_event_ref: 'Retreat' }
    const elsewhere = { ...session, id: 'g-elsewhere', scope_id: 's2', scope_ref: 'Day two', parent_event_id: 'e9', parent_event_ref: 'Outreach' }
    const day = { ...session, id: 'g-day', scope_type: 'RETREAT_DAY', scope_id: 'd1' }

    /** The events offered, then the sessions of the event 'e1'. */
    async function offered(activeGrantId: string, grants: object[]) {
      signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role: 'Event coordinator', scope: [{ kind: 'EVENT', eventId: 'e1' }], activeGrantId })
      const calls = stubFetch(200, { grants })
      const lists = [await api.listPlaces('EVENT', null), await api.listPlaces('RETREAT_SESSION', 'e1')]
      expect(calls.every((call) => call.url === '/me')).toBe(true)
      expect(lists.every((list) => list.isPartial)).toBe(true)
      return lists.map((list) => list.places)
    }
    const retreat = { id: 'e1', name: 'Retreat' }
    const dayOne = { id: 's1', name: 'Day one' }

    it('name only the places of the access they work under', async () => {
      const all = [event, session, elsewhere]
      expect(await offered('g-event', all)).toEqual([[retreat], []])
      expect(await offered('g-elsewhere', all)).toEqual([[{ id: 'e9', name: 'Outreach' }], []])
      expect(await offered('g-event', [{ ...event, revoked_at: '2026-01-01' }, session])).toEqual([[], []])
    })

    it('reach a session through its event', async () => {
      expect(await offered('g-session', [session, elsewhere])).toEqual([[retreat], [dayOne]])
    })

    it('add the sessions an event’s access extends to', async () => {
      expect(await offered('g-event', [{ ...event, include_descendants: true }, session, elsewhere])).toEqual([[retreat], [dayOne]])
    })

    it('name every event while they work across the organization', async () => {
      const everywhere = { ...event, id: 'g-org', scope_type: 'ORGANIZATION', scope_id: null, scope_ref: '' }
      signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role: 'Event coordinator', scope: [{ kind: 'ORGANIZATION' }], activeGrantId: 'g-org' })
      const calls = stubFetch(200, { grants: [everywhere, session] }, { items: [{ id: 'e2', title: 'Open day' }], next_cursor: 'more' }, { items: [{ id: 'e1', title: 'Gala' }], next_cursor: null })
      expect(await api.listPlaces('EVENT', null)).toEqual({ places: [{ id: 'e1', name: 'Gala' }, { id: 'e2', name: 'Open day' }], isPartial: false })
      expect(calls.map((call) => call.url)).toEqual(['/me', '/events?limit=100', '/events?limit=100&cursor=more'])
      stubFetch(200, { grants: [everywhere, session, elsewhere] })
      expect((await api.listPlaces('RETREAT_SESSION', 'e1')).places).toEqual([dayOne])
    })

    it('offer nothing for access to one day, which no task can be filed under', async () => {
      expect(await offered('g-day', [day, session])).toEqual([[], []])
    })
  })
})
