import { apiBaseUrl } from '@/lib/apiMode'
import { createTransport, segment, withQuery } from '@/lib/records/transport'
import type { CursorPage, OwnWorkspace, PinnedRecord, WorkspacesApi } from './types'

export const PAGE_SIZE = 25

export function createWorkspacesApi(baseUrl: string): WorkspacesApi {
  const { read, create, change } = createTransport(baseUrl)
  const committee = (id: string) => `/workspaces/${segment(id)}`
  const motion = ({ id, workspace_id }: { id: string; workspace_id: string }) => `${committee(workspace_id)}/motions/${segment(id)}`
  const link = (id: string) => `/collaboration-links/${segment(id)}`
  const windows = (schoolId: string) => `/coordination/schools/${segment(schoolId)}/windows`
  const window = (id: string) => `/coordination/windows/${segment(id)}`
  const page = <T>(path: string, cursor: string | null, signal?: AbortSignal) => read<CursorPage<T>>(withQuery(path, { limit: PAGE_SIZE, cursor }), signal)

  return {
    listOwn: async (signal) => (await read<{ items: OwnWorkspace[] }>('/workspaces/mine', signal)).items,
    listWorkspaces: (cursor, signal) => page('/workspaces', cursor, signal),
    getWorkspace: (id, signal) => read(committee(id), signal),
    createWorkspace: (input, options) => create('/workspaces', input, options),
    archiveWorkspace: (id, reason, options) => change('POST', `${committee(id)}/archive`, { reason }, options),
    getRoster: (id, signal) => read(`${committee(id)}/members`, signal),
    appoint: (id, input, options) => create(`${committee(id)}/members`, input, options),
    removeMember: (row, note, options) => create(`${committee(row.workspace_id)}/members/${segment(row.id)}/remove`, { note }, options),

    listMotions: (id, cursor, signal) => page(`${committee(id)}/motions`, cursor, signal),
    createMotion: (id, input, options) => create(`${committee(id)}/motions`, input, options),
    vote: (row, choice, options) => create(`${motion(row)}/votes`, { choice }, options),
    closeMotion: (row, outcome, options) => change('POST', `${motion(row)}/finalize`, { outcome }, options),
    standAside: (row, reason, options) => create(`${committee(row.workspace_id)}/recusals`, { motion_id: row.id, reason }, options),

    listLinks: (cursor, signal) => page('/collaboration-links', cursor, signal),
    proposeLink: (input, options) => create('/collaboration-links', input, options),
    approveSource: (id, options) => change('POST', `${link(id)}/approve-source`, undefined, options),
    acceptTarget: (id, options) => change('POST', `${link(id)}/accept-target`, undefined, options),
    revokeLink: (id, reason, options) => change('POST', `${link(id)}/revoke`, { reason }, options),
    listPinnedRecords: async (signal) => (await read<{ items: PinnedRecord[] }>('/pinned-records', signal)).items,

    listSchools: (search, signal) => read(withQuery('/coordination/schools', { search: search.trim() }), signal),
    getCalendar: (schoolId, { starts_at, ends_at }, signal) => read(withQuery(windows(schoolId), { starts_at, ends_at }), signal),
    getWindow: (id, signal) => read(window(id), signal),
    planWindow: (schoolId, input, options) => create(windows(schoolId), input, options),
    changeWindow: (id, changes, options) => change('PATCH', window(id), changes, options),
  }
}

export const workspacesApi = createWorkspacesApi(apiBaseUrl)
