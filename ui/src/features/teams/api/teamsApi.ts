import { apiBaseUrl, isServerApiMode } from '@/lib/apiMode'
import { can } from '@/lib/permissions'
import { signedInUser } from '@/lib/session'
import { mockTeamsApi } from './mockAdapter'
import { createTransport, segment, withQuery } from './transport'
import type { CursorPage, MemberQuery, Place, PlaceKind, PlaceList, TaskQuery, TeamMember, TeamsApi } from './types'

const PAGE_SIZE = 25
const MEMBER_CHOICES = 50
const PLACES_PAGE_SIZE = 100
/** The most pages a list of places reads. A longer list is cut off and says so. */
const MAX_PLACE_PAGES = 5

const MEMBERS = '/team-members'
const DUTIES = '/duties'
const TASKS = '/tasks'

interface ScopeRow {
  id: string
  name: string
}

interface GrantRow {
  id: string
  scope_type: string
  scope_id: string | null
  scope_ref: string
  parent_event_id: string | null
  parent_event_ref: string
  include_descendants: boolean
  revoked_at: string | null
}

const memberParams = (query: MemberQuery) => ({
  search: query.search.trim(),
  status: query.status,
  volunteer_role: query.role,
  volunteers_only: query.volunteersOnly,
  archived: query.archived,
  sort: query.sort,
})

const taskParams = ({ search, show, owner, mine, archived, sort }: TaskQuery) => ({
  search: search.trim(),
  open_only: show === 'OPEN',
  overdue: show === 'OVERDUE',
  state: show === 'OPEN' || show === 'OVERDUE' ? '' : show,
  owner_id: owner,
  mine,
  archived,
  sort,
})

export function createTeamsApi(baseUrl: string): TeamsApi {
  const { read, create, change } = createTransport(baseUrl)
  const member = (id: string) => `${MEMBERS}/${segment(id)}`
  const duty = (id: string) => `${DUTIES}/${segment(id)}`
  const task = (id: string) => `${TASKS}/${segment(id)}`

  async function registeredPlaces(kind: PlaceKind, eventId: string | null, signal?: AbortSignal): Promise<PlaceList> {
    const places: Place[] = []
    for (let page = 0; page < MAX_PLACE_PAGES; page += 1) {
      const query = { kind, parent_id: eventId, offset: page * PLACES_PAGE_SIZE, limit: PLACES_PAGE_SIZE }
      const { items } = await read<{ items: ScopeRow[] }>(withQuery('/scopes', query), signal)
      places.push(...items.map(({ id, name }) => ({ id, name })))
      if (items.length < PLACES_PAGE_SIZE) return { places, isPartial: false }
    }
    return { places, isPartial: true }
  }

  /** Whoever works across the whole organization reads the events themselves. */
  async function openEvents(signal?: AbortSignal): Promise<PlaceList> {
    const places: Place[] = []
    let cursor: string | null = null
    for (let page = 0; page < MAX_PLACE_PAGES; page += 1) {
      const found: CursorPage<{ id: string; title: string }> = await read(withQuery('/events', { limit: PLACES_PAGE_SIZE, cursor }), signal)
      places.push(...found.items.map(({ id, title }) => ({ id, name: title })))
      cursor = found.next_cursor
      if (cursor === null) break
    }
    return { places: places.sort((a, b) => a.name.localeCompare(b.name)), isPartial: cursor !== null }
  }

  /** The register is open to few roles. Everyone else can still name the places covered by the access they work under. */
  async function grantedPlaces(kind: PlaceKind, eventId: string | null, signal?: AbortSignal): Promise<PlaceList> {
    const { grants } = await read<{ grants: GrantRow[] }>('/me', signal)
    const live = grants.filter((grant) => !grant.revoked_at)
    const inUse = live.find((grant) => grant.id === signedInUser.activeGrantId)
    if (kind === 'EVENT' && inUse?.scope_type === 'ORGANIZATION') return openEvents(signal)
    const isOpen = (grant: GrantRow) =>
      grant === inUse || inUse?.scope_type === 'ORGANIZATION' || (inUse?.include_descendants && grant.parent_event_id === inUse.scope_id)
    const places = new Map<string, Place>()
    for (const grant of live.filter(isOpen)) {
      const isSession = grant.scope_type === 'RETREAT_SESSION'
      if (grant.scope_type === kind && grant.scope_id && (!isSession || grant.parent_event_id === eventId)) {
        places.set(grant.scope_id, { id: grant.scope_id, name: grant.scope_ref })
      } else if (kind === 'EVENT' && isSession && grant.parent_event_id) {
        // A session is chosen within its event.
        places.set(grant.parent_event_id, { id: grant.parent_event_id, name: grant.parent_event_ref })
      }
    }
    return { places: [...places.values()].sort((a, b) => a.name.localeCompare(b.name)), isPartial: true }
  }

  return {
    getSummary: (signal) => read('/team-summary', signal),

    getMyMember: async (signal) => (await read<{ member: TeamMember | null }>(`${MEMBERS}/me`, signal)).member,
    listMembers: (query, cursor, signal) => read(withQuery(MEMBERS, { ...memberParams(query), limit: PAGE_SIZE, cursor }), signal),
    getMember: (id, signal) => read(member(id), signal),
    createMember: (input, options) => create(MEMBERS, input, options),
    updateMember: (id, changes, options) => change('PATCH', member(id), changes, options),
    archiveMember: (id, reason, options) => change('POST', `${member(id)}/archive`, { reason }, options),
    restoreMember: (id, options) => change('POST', `${member(id)}/restore`, undefined, options),
    deleteMember: (id, options) => change('DELETE', member(id), undefined, options),
    linkAccount: (id, userId, options) => change('POST', `${member(id)}/account-link`, { user_id: userId }, options),
    unlinkAccount: (id, options) => change('DELETE', `${member(id)}/account-link`, undefined, options),

    listDuties: ({ duty: type, scope, period }, cursor, signal) =>
      read(withQuery(DUTIES, { duty: type, scope_type: scope, period, limit: PAGE_SIZE, cursor }), signal),
    getDuty: (id, signal) => read(duty(id), signal),
    createDuty: (input, options) => create(DUTIES, input, options),
    updateDuty: (id, changes, options) => change('PATCH', duty(id), changes, options),
    handOverDuty: (id, input, options) => change('POST', `${duty(id)}/handover`, input, options),

    listTasks: (query, cursor, signal) => read(withQuery(TASKS, { ...taskParams(query), limit: PAGE_SIZE, cursor }), signal),
    getTask: (id, signal) => read(task(id), signal),
    listTaskHistory: (id, cursor, signal) => read(withQuery(`${task(id)}/history`, { limit: PAGE_SIZE, cursor }), signal),
    createTask: (input, options) => create(TASKS, input, options),
    updateTask: (id, changes, options) => change('PATCH', task(id), changes, options),
    moveTask: (id, step, options) => change('POST', `${task(id)}/transition`, step, options),
    archiveTask: (id, reason, options) => change('POST', `${task(id)}/archive`, { reason }, options),
    restoreTask: (id, options) => change('POST', `${task(id)}/restore`, undefined, options),

    listMemberChoices: async (search, signal) => {
      const query = { search: search.trim(), sort: 'name', limit: MEMBER_CHOICES }
      const { items, next_cursor } = await read<CursorPage<TeamMember>>(withQuery(MEMBERS, query), signal)
      return {
        members: items.filter((m) => m.status !== 'Inactive').map(({ id, name, status }) => ({ id, name, status })),
        isPartial: next_cursor !== null,
      }
    },
    listPlaces: (kind, eventId, signal) =>
      can(signedInUser, 'access.roster') ? registeredPlaces(kind, eventId, signal) : grantedPlaces(kind, eventId, signal),
  }
}

export const teamsApi: TeamsApi = isServerApiMode ? createTeamsApi(apiBaseUrl) : mockTeamsApi
