import { useMemo } from 'react'
import { keepPreviousData, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { teamsApi } from '../api/teamsApi'
import type { MemberQuery, TeamMember } from '../api/types'
import { memberFilters } from '../model/filters'
import { paged, rowsOf } from './paging'
import { useLinkFilters, useSettled } from './useLinkFilters'
import { useTeamsKeys } from './useTeamsKeys'

/** Team members matching the filters in the page's link. */
export function useTeamMembers({ volunteersOnly = false } = {}) {
  const keys = useTeamsKeys()
  const { filters, setFilters } = useLinkFilters(memberFilters)
  const query: MemberQuery = { ...filters, search: useSettled(filters.search), volunteersOnly }
  const list = useInfiniteQuery({
    queryKey: keys.memberList(query),
    ...paged((cursor, signal) => teamsApi.listMembers(query, cursor, signal)),
    placeholderData: keepPreviousData,
  })
  return { filters, setFilters, list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

/** One member as the server has them now, starting from the row that was opened. */
export function useTeamMember(row: TeamMember | null) {
  const keys = useTeamsKeys()
  const id = row?.id ?? ''
  return useQuery({
    queryKey: keys.member(id),
    queryFn: ({ signal }) => teamsApi.getMember(id, signal),
    enabled: row !== null,
    initialData: row ?? undefined,
    // The row may be newer than a copy kept from an earlier visit, so the record is always read again.
    staleTime: 0,
  })
}
