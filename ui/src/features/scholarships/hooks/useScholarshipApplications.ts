import { useEffect, useMemo, useState } from 'react'
import { keepPreviousData, useInfiniteQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { scholarshipKeys } from '../api/keys'
import { staffApi } from '../api/staffApi'
import type { ApplicationItem, ApplicationQuery, CursorPage } from '../api/types'
import { queryOf, withFilters } from '../model/filters'

const TYPING_PAUSE_MS = 300

/** The value once it has stopped changing, so typing a name sends one search and not one per letter. */
function useSettled(value: string): string {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), TYPING_PAUSE_MS)
    return () => clearTimeout(timer)
  }, [value])
  return settled
}

export const applicationsQuery = (query: ApplicationQuery) => ({
  queryKey: scholarshipKeys.applicationList(query),
  queryFn: ({ pageParam, signal }: { pageParam: string | null; signal: AbortSignal }) => staffApi.listApplications(query, pageParam, signal),
  initialPageParam: null as string | null,
  getNextPageParam: (page: CursorPage<ApplicationItem>) => page.next_cursor,
})

/** The list the page's link describes. The link is the only copy of the filters. */
export function useScholarshipApplications() {
  const [params, setParams] = useSearchParams()
  const filters = useMemo(() => queryOf(params), [params])
  const query: ApplicationQuery = { ...filters, search: useSettled(filters.search) }
  const list = useInfiniteQuery({ ...applicationsQuery(query), placeholderData: keepPreviousData })
  return {
    filters,
    setFilters: (change: Partial<ApplicationQuery>) => setParams((current) => withFilters(current, change), { replace: true }),
    list,
    rows: useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]),
  }
}
