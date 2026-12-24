import { useMemo } from 'react'
import { keepPreviousData, useInfiniteQuery } from '@tanstack/react-query'
import { teamsApi } from '../api/teamsApi'
import type { TaskQuery } from '../api/types'
import { taskFilters } from '../model/filters'
import { paged, rowsOf } from './paging'
import { useLinkFilters, useSettled } from './useLinkFilters'
import { useTeamsKeys } from './useTeamsKeys'

export function useTasks() {
  const keys = useTeamsKeys()
  const { filters, setFilters } = useLinkFilters(taskFilters)
  const query: TaskQuery = { ...filters, search: useSettled(filters.search) }
  const list = useInfiniteQuery({
    queryKey: keys.taskList(query),
    ...paged((cursor, signal) => teamsApi.listTasks(query, cursor, signal)),
    placeholderData: keepPreviousData,
  })
  return { filters, setFilters, list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}
