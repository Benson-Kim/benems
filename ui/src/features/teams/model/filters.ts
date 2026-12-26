import { flag, linkFilters, oneOf, recordId, text } from '@/lib/records/linkFilters'
import type { DutyQuery, MemberFilters, TaskQuery } from '../api/types'
import {
  DUTY_PERIODS,
  DUTY_SCOPES,
  DUTY_TYPES,
  MEMBER_SORTS,
  MEMBER_STATUSES,
  TASK_SHOWS,
  TASK_SORTS,
  VOLUNTEER_ROLES,
} from './enums'

export { MAX_SEARCH } from '@/lib/records/linkFilters'

export const TEAM_VIEWS = ['members', 'duties', 'tasks'] as const
export type TeamView = (typeof TEAM_VIEWS)[number]

export const memberFilters = linkFilters<MemberFilters>({
  search: text,
  status: oneOf(MEMBER_STATUSES, ''),
  role: oneOf(VOLUNTEER_ROLES, ''),
  archived: flag,
  sort: oneOf(MEMBER_SORTS, 'name'),
})

export const dutyFilters = linkFilters<DutyQuery>({
  duty: oneOf(DUTY_TYPES, ''),
  scope: oneOf(DUTY_SCOPES, ''),
  period: oneOf(DUTY_PERIODS, ''),
})

export const taskFilters = linkFilters<TaskQuery>({
  search: text,
  show: oneOf(TASK_SHOWS, ''),
  owner: recordId,
  mine: flag,
  archived: flag,
  sort: oneOf(TASK_SORTS, '-created_at'),
})

const viewOf = oneOf(TEAM_VIEWS, 'members')
export const teamViewOf = (params: URLSearchParams): TeamView => viewOf(params.get('view'))
/** Each tab has its own filters, so moving to another one starts it afresh. */
export const teamViewLink = (view: TeamView) => new URLSearchParams(view === 'members' ? {} : { view })
