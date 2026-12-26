import { useMemo } from 'react'
import { keepPreviousData, useInfiniteQuery, useQueries, useQuery, type QueryKey } from '@tanstack/react-query'
import { useLinkFilters, useSettled } from '@/components/records/useLinkFilters'
import { paged, rowsOf } from '@/lib/records/paging'
import { missionsApi } from '../api/missionsApi'
import type { CursorPage, EventQuery, MissionQuery } from '../api/types'
import { eventFilters, missionFilters } from '../model/filters'
import { useMissionsKeys } from './useMissionsKeys'

type LoadPage<T> = (cursor: string | null, signal: AbortSignal) => Promise<CursorPage<T>>

function usePagedList<T>(queryKey: QueryKey, load: LoadPage<T>, enabled = true) {
  const list = useInfiniteQuery({ queryKey, ...paged(load), enabled })
  return { list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

export function useEvents() {
  const keys = useMissionsKeys()
  const { filters, setFilters } = useLinkFilters(eventFilters)
  const query: EventQuery = { ...filters, search: useSettled(filters.search) }
  const list = useInfiniteQuery({
    queryKey: keys.events(query),
    ...paged((cursor, signal) => missionsApi.listEvents(query, cursor, signal)),
    placeholderData: keepPreviousData,
  })
  return { filters, setFilters, list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

export function useMissions() {
  const keys = useMissionsKeys()
  const { filters, setFilters } = useLinkFilters(missionFilters)
  const query: MissionQuery = { ...filters, search: useSettled(filters.search) }
  const list = useInfiniteQuery({
    queryKey: keys.missions(query),
    ...paged((cursor, signal) => missionsApi.listMissions(query, cursor, signal)),
    placeholderData: keepPreviousData,
  })
  return { filters, setFilters, list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

/** The parts of one mission trip: its visits, its retreat and anything else planned under it. */
export function useActivities(missionId: string) {
  const query: EventQuery = { search: '', type: '', phase: '', archived: false, parent: missionId }
  return usePagedList(useMissionsKeys().events(query), (cursor, signal) => missionsApi.listEvents(query, cursor, signal))
}

export const useEvent = (id: string) =>
  useQuery({ queryKey: useMissionsKeys().event(id), queryFn: ({ signal }) => missionsApi.getEvent(id, signal), enabled: Boolean(id) })

export const useMission = (id: string) =>
  useQuery({ queryKey: useMissionsKeys().mission(id), queryFn: ({ signal }) => missionsApi.getMission(id, signal), enabled: Boolean(id) })

export const useVisit = (id: string) =>
  useQuery({ queryKey: useMissionsKeys().visit(id), queryFn: ({ signal }) => missionsApi.getVisit(id, signal), enabled: Boolean(id) })

export const useParticipants = (eventId: string) =>
  usePagedList(useMissionsKeys().participants(eventId), (cursor, signal) => missionsApi.listParticipants(eventId, cursor, signal))

export const useAssignments = (eventId: string, dayId: string | null = null) =>
  usePagedList(useMissionsKeys().assignments(eventId, dayId), (cursor, signal) => missionsApi.listAssignments(eventId, dayId, cursor, signal))

export const useLogistics = (eventId: string) =>
  usePagedList(useMissionsKeys().logistics(eventId), (cursor, signal) => missionsApi.listLogistics(eventId, cursor, signal))

export const useVisits = (missionId: string) =>
  usePagedList(useMissionsKeys().visits(missionId), (cursor, signal) => missionsApi.listVisits(missionId, cursor, signal))

export const useScheduleChanges = (missionId: string) =>
  usePagedList(useMissionsKeys().scheduleChanges(missionId), (cursor, signal) => missionsApi.listScheduleChanges(missionId, cursor, signal))

export const useDecisions = (missionId: string) =>
  usePagedList(useMissionsKeys().decisions(missionId), (cursor, signal) => missionsApi.listDecisions(missionId, cursor, signal))

export const usePacks = (missionId: string) =>
  usePagedList(useMissionsKeys().packs(missionId), (cursor, signal) => missionsApi.listPacks(missionId, cursor, signal))

export const useAttendance = (dayId: string) =>
  usePagedList(useMissionsKeys().attendance(dayId), (cursor, signal) => missionsApi.listAttendance(dayId, cursor, signal))

export const useSchoolCounts = (dayId: string) =>
  usePagedList(useMissionsKeys().counts(dayId), (cursor, signal) => missionsApi.listCounts(dayId, cursor, signal))

/** The three days of a retreat, in order. */
export function useRetreatDays(retreatId: string | null) {
  const query = useQuery({
    queryKey: useMissionsKeys().days(retreatId ?? ''),
    queryFn: ({ signal }) => missionsApi.listDays(retreatId ?? '', signal),
    enabled: retreatId !== null,
  })
  const days = useMemo(() => [...(query.data?.items ?? [])].sort((a, b) => a.day_number - b.day_number), [query.data])
  return { query, days }
}

export const useRetreatDay = (id: string) =>
  useQuery({ queryKey: useMissionsKeys().day(id), queryFn: ({ signal }) => missionsApi.getDay(id, signal), enabled: Boolean(id) })

export const useSession = (id: string) =>
  useQuery({ queryKey: useMissionsKeys().session(id), queryFn: ({ signal }) => missionsApi.getSession(id, signal), enabled: Boolean(id) })

/** The sessions of one or more days, joined in the order the days are given. */
export function useSessions(dayIds: readonly string[]) {
  const keys = useMissionsKeys()
  return useQueries({
    queries: dayIds.map((id) => ({ queryKey: keys.sessions(id), queryFn: ({ signal }: { signal: AbortSignal }) => missionsApi.listSessions(id, signal) })),
    combine: (results) => ({
      sessions: results.flatMap((result) => result.data?.items ?? []),
      isPending: results.some((result) => result.isPending),
      isError: results.some((result) => result.isError),
      isFetching: results.some((result) => result.isFetching),
      refetch: () => results.forEach((result) => void result.refetch()),
    }),
  })
}

/** The retreat days and sessions this person was given on their own, without the event around them. */
export const useGrantedPlaces = (enabled: boolean) =>
  useQuery({ queryKey: useMissionsKeys().grantedPlaces, queryFn: ({ signal }) => missionsApi.listGrantedPlaces(signal), enabled })
