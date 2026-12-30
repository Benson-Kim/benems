import { useMemo } from 'react'
import { useInfiniteQuery, useQuery, type QueryKey } from '@tanstack/react-query'
import { useSettled } from '@/components/records/useLinkFilters'
import { paged, rowsOf } from '@/lib/records/paging'
import { useSignedInUser } from '@/lib/session'
import { workspacesKeys } from '../api/keys'
import { workspacesApi } from '../api/workspacesApi'
import type { CursorPage, Period } from '../api/types'

export function useWorkspacesKeys() {
  const user = useSignedInUser()
  return useMemo(() => workspacesKeys(user), [user])
}

function usePagedList<T>(queryKey: QueryKey, load: (cursor: string | null, signal: AbortSignal) => Promise<CursorPage<T>>) {
  const list = useInfiniteQuery({ queryKey, ...paged(load) })
  return { list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

export const useOwnWorkspaces = () => useQuery({ queryKey: useWorkspacesKeys().own, queryFn: ({ signal }) => workspacesApi.listOwn(signal) })

export const useWorkspaces = () => usePagedList(useWorkspacesKeys().list, (cursor, signal) => workspacesApi.listWorkspaces(cursor, signal))

export const useWorkspace = (id: string) =>
  useQuery({ queryKey: useWorkspacesKeys().one(id), queryFn: ({ signal }) => workspacesApi.getWorkspace(id, signal), enabled: Boolean(id) })

export const useRoster = (id: string) =>
  useQuery({ queryKey: useWorkspacesKeys().roster(id), queryFn: ({ signal }) => workspacesApi.getRoster(id, signal), enabled: Boolean(id) })

export const useMotions = (id: string) => usePagedList(useWorkspacesKeys().motions(id), (cursor, signal) => workspacesApi.listMotions(id, cursor, signal))

export const useLinks = () => usePagedList(useWorkspacesKeys().links, (cursor, signal) => workspacesApi.listLinks(cursor, signal))

export const usePinnedRecords = () => useQuery({ queryKey: useWorkspacesKeys().pinned, queryFn: ({ signal }) => workspacesApi.listPinnedRecords(signal) })

export function useSchoolSearch(text: string) {
  const search = useSettled(text)
  return useQuery({ queryKey: useWorkspacesKeys().schools(search), queryFn: ({ signal }) => workspacesApi.listSchools(search, signal) })
}

/** One visit as it is now, for the form that changes it. */
export const useWindow = (id: string) =>
  useQuery({ queryKey: useWorkspacesKeys().window(id), queryFn: ({ signal }) => workspacesApi.getWindow(id, signal), enabled: Boolean(id) })

export const useCalendar = (schoolId: string, period: Period) =>
  useQuery({
    queryKey: useWorkspacesKeys().calendar(schoolId, period),
    queryFn: ({ signal }) => workspacesApi.getCalendar(schoolId, period, signal),
    enabled: Boolean(schoolId),
  })
