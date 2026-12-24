import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { teamsApi } from '../api/teamsApi'
import type { Task } from '../api/types'
import { paged, rowsOf } from './paging'
import { useTeamsKeys } from './useTeamsKeys'

/** One task as the server has it now, starting from the row that was opened, and its history. */
export function useTaskDetail(row: Task) {
  const keys = useTeamsKeys()
  const detail = useQuery({
    queryKey: keys.task(row.id),
    queryFn: ({ signal }) => teamsApi.getTask(row.id, signal),
    initialData: row,
    // The row may be newer than a copy kept from an earlier visit, so the record is always read again.
    staleTime: 0,
  })
  const history = useInfiniteQuery({
    queryKey: keys.taskHistory(row.id),
    ...paged((cursor, signal) => teamsApi.listTaskHistory(row.id, cursor, signal)),
  })
  return { detail, history, steps: rowsOf(history.data) }
}
