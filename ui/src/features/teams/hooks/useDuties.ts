import { useMemo } from 'react'
import { keepPreviousData, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { teamsApi } from '../api/teamsApi'
import type { Duty } from '../api/types'
import { dutyFilters } from '../model/filters'
import { paged, rowsOf } from './paging'
import { useLinkFilters } from './useLinkFilters'
import { useTeamsKeys } from './useTeamsKeys'

export function useDuties() {
  const keys = useTeamsKeys()
  const { filters, setFilters } = useLinkFilters(dutyFilters)
  const list = useInfiniteQuery({
    queryKey: keys.dutyList(filters),
    ...paged((cursor, signal) => teamsApi.listDuties(filters, cursor, signal)),
    placeholderData: keepPreviousData,
  })
  return { filters, setFilters, list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

/** One duty as the server has it now, starting from the row that was opened. */
export function useDuty(row: Duty | null) {
  const keys = useTeamsKeys()
  const id = row?.id ?? ''
  return useQuery({
    queryKey: keys.duty(id),
    queryFn: ({ signal }) => teamsApi.getDuty(id, signal),
    enabled: row !== null,
    initialData: row ?? undefined,
    // The row may be newer than a copy kept from an earlier visit, so the record is always read again.
    staleTime: 0,
  })
}
