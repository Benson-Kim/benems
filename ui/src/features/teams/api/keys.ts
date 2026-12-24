import type { DutyQuery, MemberQuery, PlaceKind, TaskQuery } from './types'

/**
 * Cache keys for one sign-in. The session is part of every key, so an answer that arrives after a change of
 * person is never shown to the next one. Lists and single records are apart: a change refreshes every list,
 * and only the record it touched.
 */
export function teamsKeys(session: number) {
  const all = ['teams', session] as const
  const lists = [...all, 'lists'] as const
  const records = [...all, 'records'] as const
  return {
    all,
    lists,
    summary: [...lists, 'summary'] as const,
    me: [...lists, 'me'] as const,
    memberList: (query: MemberQuery) => [...lists, 'members', query] as const,
    memberChoices: (search: string) => [...lists, 'member-choices', search] as const,
    dutyList: (query: DutyQuery) => [...lists, 'duties', query] as const,
    taskList: (query: TaskQuery) => [...lists, 'tasks', query] as const,
    member: (id: string) => [...records, 'member', id] as const,
    duty: (id: string) => [...records, 'duty', id] as const,
    task: (id: string) => [...records, 'task', id] as const,
    taskHistory: (id: string) => [...records, 'task-history', id] as const,
    places: (kind: PlaceKind, eventId: string | null) => [...all, 'places', kind, eventId] as const,
  }
}

export type TeamsKeys = ReturnType<typeof teamsKeys>
