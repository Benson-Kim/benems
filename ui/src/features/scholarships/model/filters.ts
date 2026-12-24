import type { ApplicationQuery } from '../api/types'
import { APPLICATION_SORTS, APPLICATION_STATES } from './enums'
import { searchText } from './validation'

const DEFAULT_SORT: ApplicationQuery['sort'] = '-created_at'
const CYCLE_ID = /^[A-Za-z0-9-]{1,64}$/

const oneOf = <T extends string>(options: readonly T[], value: string | null): T | null => options.find((option) => option === value) ?? null

/** The filters a link asks for. Anything unreadable is left out, so an old or edited link still opens the list. */
export function queryOf(params: URLSearchParams): ApplicationQuery {
  const cycle = params.get('cycle') ?? ''
  return {
    search: searchText(params.get('search') ?? ''),
    cycleId: CYCLE_ID.test(cycle) ? cycle : '',
    state: oneOf(APPLICATION_STATES, params.get('state')) ?? '',
    sort: oneOf(APPLICATION_SORTS, params.get('sort')) ?? DEFAULT_SORT,
  }
}

/** The link for a changed set of filters. Defaults are left out, and other parts of the link are kept. */
export function withFilters(params: URLSearchParams, change: Partial<ApplicationQuery>): URLSearchParams {
  const next = { ...queryOf(params), ...change }
  const result = new URLSearchParams(params)
  const set = (name: string, value: string) => (value ? result.set(name, value) : result.delete(name))
  set('search', searchText(next.search))
  set('cycle', next.cycleId)
  set('state', next.state)
  set('sort', next.sort === DEFAULT_SORT ? '' : next.sort)
  return result
}
