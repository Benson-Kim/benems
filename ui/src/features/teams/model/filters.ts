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

export const MAX_SEARCH = 100

export const TEAM_VIEWS = ['members', 'duties', 'tasks'] as const
export type TeamView = (typeof TEAM_VIEWS)[number]

const RECORD_ID = /^[A-Za-z0-9-]{1,64}$/

type Value = string | boolean
/** How one filter is read from a link. Anything unreadable gives the default, so an old or edited link still opens the list. */
type Reader<T> = (raw: string | null) => T

const oneOf =
  <T extends string, D extends string>(options: readonly T[], fallback: D): Reader<T | D> =>
  (raw) =>
    options.find((option) => option === raw) ?? fallback
const text: Reader<string> = (raw) => (raw ?? '').slice(0, MAX_SEARCH)
const flag: Reader<boolean> = (raw) => raw === '1'
const recordId: Reader<string> = (raw) => (raw && RECORD_ID.test(raw) ? raw : '')

export interface LinkFilters<T> {
  read: (params: URLSearchParams) => T
  /** The link for a changed set of filters. Defaults are left out, and other parts of the link are kept. */
  write: (params: URLSearchParams, change: Partial<T>) => URLSearchParams
}

function linkFilters<T extends object>(readers: { [K in keyof T]: Reader<T[K]> }): LinkFilters<T> {
  const names = Object.keys(readers) as (keyof T & string)[]
  const read = (params: URLSearchParams) => Object.fromEntries(names.map((name) => [name, readers[name](params.get(name))])) as T
  return {
    read,
    write: (params, change) => {
      const next = { ...read(params), ...change }
      const result = new URLSearchParams(params)
      for (const name of names) {
        const value = next[name] as Value
        if (value === readers[name](null)) result.delete(name)
        else result.set(name, value === true ? '1' : String(value).slice(0, MAX_SEARCH))
      }
      return result
    },
  }
}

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
