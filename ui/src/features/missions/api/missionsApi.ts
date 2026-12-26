import { apiErrorCode, apiErrorMessage, fileFetch } from '@/lib/apiClient'
import { apiBaseUrl } from '@/lib/apiMode'
import { StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { createTransport, segment, withQuery } from '@/lib/records/transport'
import { NotFoundError } from '@/lib/storeTypes'
import type { CursorPage, GrantedPlace, MissionsApi } from './types'

export const PAGE_SIZE = 25
/** A choice list is searched on the server when it is longer than this. */
export const CHOICES = 50
const PACK_TYPE = 'text/csv;charset=utf-8'

interface GrantRow {
  scope_type: string
  scope_id: string | null
  scope_ref: string
  revoked_at: string | null
}

export function createMissionsApi(baseUrl: string): MissionsApi {
  const { read, create, change } = createTransport(baseUrl)
  const event = (id: string) => `/events/${segment(id)}`
  const mission = (id: string) => `/mission-trips/${segment(id)}`
  const visit = (id: string) => `/school-visits/${segment(id)}`
  const day = (id: string) => `/retreat-days/${segment(id)}`
  const session = (id: string) => `/retreat-sessions/${segment(id)}`
  const assignment = (id: string) => `/volunteer-assignments/${segment(id)}`
  const pack = ({ id, event_id }: { id: string; event_id: string }) => `${mission(event_id)}/operations-pack/${segment(id)}`
  const page = <T>(path: string, cursor: string | null, signal?: AbortSignal, query: Record<string, string | boolean | null> = {}) =>
    read<CursorPage<T>>(withQuery(path, { ...query, limit: PAGE_SIZE, cursor }), signal)

  return {
    listEvents: ({ search, type, phase, archived, parent }, cursor, signal) =>
      page('/events', cursor, signal, { search: search.trim(), type, phase, archived, parent_event_id: parent }),
    getEvent: (id, signal) => read(event(id), signal),
    createEvent: (input, options) => create('/events', input, options),
    updateEvent: (id, changes, options) => change('PATCH', event(id), changes, options),
    moveEvent: (id, command, options) => change('POST', `${event(id)}/transition`, { command }, options),
    archiveEvent: (id, reason, options) => change('POST', `${event(id)}/archive`, { reason }, options),
    restoreEvent: (id, options) => change('POST', `${event(id)}/restore`, undefined, options),

    listParticipants: (id, cursor, signal) => page(`${event(id)}/participants`, cursor, signal),
    addParticipant: (id, input, options) => create(`${event(id)}/participants`, input, options),
    updateParticipant: (row, changes, options) => change('PATCH', `${event(row.event_id)}/participants/${segment(row.id)}`, changes, options),

    listAssignments: (id, dayId, cursor, signal) => page(`${event(id)}/volunteer-assignments`, cursor, signal, { day_id: dayId }),
    proposeVolunteer: (id, input, options) => create(`${event(id)}/volunteer-assignments`, input, options),
    confirmVolunteer: (id, options) => change('POST', `${assignment(id)}/confirm`, undefined, options),
    releaseVolunteer: (id, options) => change('POST', `${assignment(id)}/release`, undefined, options),

    listLogistics: (id, cursor, signal) => page(`${event(id)}/logistics`, cursor, signal),
    addLogistics: (id, input, options) => create(`${event(id)}/logistics`, input, options),
    updateLogistics: (row, changes, options) => change('PATCH', `${event(row.event_id)}/logistics/${segment(row.id)}`, changes, options),

    listMissions: ({ search, phase, archived }, cursor, signal) => page('/mission-trips', cursor, signal, { search: search.trim(), phase, archived }),
    getMission: (id, signal) => read(mission(id), signal),
    createMission: (input, options) => create('/mission-trips', input, options),
    updateMission: (id, changes, options) => change('PATCH', mission(id), changes, options),
    reschedule: (id, input, options) => change('POST', `${mission(id)}/reschedule`, input, options),
    listScheduleChanges: (id, cursor, signal) => page(`${mission(id)}/schedule-changes`, cursor, signal),
    listDecisions: (id, cursor, signal) => page(`${mission(id)}/approvals`, cursor, signal),
    decidePlan: (id, decision, options) => change('POST', `${mission(id)}/approvals`, decision, options),

    listPacks: (id, cursor, signal) => page(`${mission(id)}/operations-pack`, cursor, signal),
    preparePack: (id, purpose, options) => create(`${mission(id)}/operations-pack`, { purpose }, options),
    downloadPack: async (ticket) => {
      const { status, body, bytes } = await fileFetch(baseUrl, `${pack(ticket)}/download`)
      if (bytes) return new Blob([bytes], { type: PACK_TYPE })
      const code = apiErrorCode(body)
      if (code === 'step_up_required') throw new StepUpRequiredError()
      if (status === 404) throw new NotFoundError()
      throw new UserFacingError(apiErrorMessage(body) ?? 'The operations pack could not be downloaded. Try again.', { code })
    },
    withdrawPack: (ticket, options) => create(`${pack(ticket)}/withdraw`, {}, options),

    listSchools: (search, signal) => read(withQuery('/events/schools', { search: search.trim(), limit: CHOICES }), signal),
    listVisits: (id, cursor, signal) => page(`${mission(id)}/school-visits`, cursor, signal),
    getVisit: (id, signal) => read(visit(id), signal),
    createVisit: (id, input, options) => change('POST', `${mission(id)}/school-visits`, input, options),
    updateVisit: (id, changes, options) => change('PATCH', visit(id), changes, options),

    createRetreat: (id, input, options) => change('POST', `${mission(id)}/retreat`, input, options),
    listDays: (id, signal) => read(`/retreats/${segment(id)}/days`, signal),
    getDay: (id, signal) => read(day(id), signal),
    updateDay: (id, changes, options) => change('PATCH', day(id), changes, options),
    listSessions: (id, signal) => read(`${day(id)}/sessions`, signal),
    getSession: (id, signal) => read(session(id), signal),
    createSession: (id, input, options) => create(`${day(id)}/sessions`, input, options),
    updateSession: (id, changes, options) => change('PATCH', session(id), changes, options),
    listAttendance: (id, cursor, signal) => page(`${day(id)}/attendance`, cursor, signal),
    recordAttendance: (id, entries, options) => create(`${day(id)}/attendance`, { entries }, options),
    listCounts: (id, cursor, signal) => page(`${day(id)}/school-counts`, cursor, signal),
    addCount: (id, input, options) => create(`${day(id)}/school-counts`, input, options),
    updateCount: (row, changes, options) => change('PATCH', `${day(row.day_id)}/school-counts/${segment(row.id)}`, changes, options),

    listGrantedPlaces: async (signal) => {
      const { grants } = await read<{ grants: GrantRow[] }>('/me', signal)
      return grants.flatMap(({ scope_type: kind, scope_id: id, scope_ref: name, revoked_at }): GrantedPlace[] =>
        id && !revoked_at && (kind === 'RETREAT_DAY' || kind === 'RETREAT_SESSION') ? [{ kind, id, name }] : [],
      )
    },
  }
}

export const missionsApi: MissionsApi = createMissionsApi(apiBaseUrl)
