import { useEffect, useMemo } from 'react'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useSettled } from '@/components/records/useLinkFilters'
import { paged, rowsOf } from '@/lib/records/paging'
import { chatApi, ROOMS } from '../api/chatApi'
import type { ReportStatus, RoomSummary } from '../api/types'
import { useChat, useChatKeys } from './useChat'

const MESSAGES_PER_PAGE = 30
/** What the worker answers does not go out of date by itself: the session says when to ask again. */
const UNTIL_TOLD = Infinity

export function useRooms() {
  const load = async (before: string | null, signal: AbortSignal) => {
    const items = await chatApi.listRooms(before, signal)
    return { items, next_cursor: items.length === ROOMS ? items[items.length - 1].last_activity_at : null }
  }
  const list = useInfiniteQuery({ queryKey: useChatKeys().rooms, ...paged(load) })
  return { list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

export function useRoom(id: string) {
  return useQuery({ queryKey: useChatKeys().room(id), queryFn: ({ signal }) => chatApi.getRoom(id, signal) })
}

/** Reads the room to its end on this device, then keeps following it while it is on screen. */
export function useFollowing(id: string) {
  const { session } = useChat()
  const query = useQuery({
    queryKey: useChatKeys().following(id),
    queryFn: () => session.readRoom(id),
    staleTime: 0,
    gcTime: 0,
  })
  const last = query.data
  useEffect(() => (last === undefined ? undefined : session.show(id, last)), [session, id, last])
  return query
}

export function useMessages(id: string) {
  const { session } = useChat()
  const list = useInfiniteQuery({
    queryKey: useChatKeys().messages(id),
    queryFn: ({ pageParam }) => session.ask('readMessages', { room_id: id, before_seq: pageParam, limit: MESSAGES_PER_PAGE }),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.before_seq,
    staleTime: UNTIL_TOLD,
  })
  const { messages, entries } = useMemo(() => {
    const pages = [...(list.data?.pages ?? [])].reverse()
    const messages = pages.flatMap((page) => page.messages)
    const entries = [
      ...messages.map((message) => ({ kind: 'message' as const, seq: message.seq, message })),
      ...pages.flatMap((page) => page.notes).map((note) => ({ kind: 'note' as const, seq: note.seq, note })),
    ]
    return { messages, entries: entries.sort((a, b) => a.seq - b.seq) }
  }, [list.data])
  return { list, messages, entries, lastRead: list.data?.pages[0].last_seq }
}

/** Remembers how far somebody has read, while they are looking. */
export function useMarkRead(room: Pick<RoomSummary, 'id' | 'last_read_seq'>, lastRead: number | undefined) {
  const { session } = useChat()
  const isNew = lastRead !== undefined && lastRead > room.last_read_seq
  useEffect(() => {
    if (!isNew) return
    const mark = () => {
      if (document.visibilityState === 'visible') void session.markRead(room.id, lastRead).catch(() => undefined)
    }
    mark()
    document.addEventListener('visibilitychange', mark)
    return () => document.removeEventListener('visibilitychange', mark)
  }, [session, room.id, lastRead, isNew])
}

export function usePeopleKeys(userIds: readonly string[]) {
  const { session } = useChat()
  const ids = [...userIds].sort()
  return useQuery({
    queryKey: useChatKeys().trust(ids),
    queryFn: () => session.ask('peopleKeys', { user_ids: ids }),
    enabled: ids.length > 0,
  })
}

export function useSafetyNumber(userId: string) {
  const { session } = useChat()
  return useQuery({
    queryKey: useChatKeys().safetyNumber(userId),
    queryFn: async () => {
      await session.followLog()
      return (await session.ask('safetyNumber', { user_id: userId })).groups
    },
    staleTime: 0,
  })
}

export function useFound(text: string, rooms: readonly RoomSummary[]) {
  const { session } = useChat()
  const asked = useSettled(text).trim()
  const found = useQuery({
    queryKey: useChatKeys().found(asked),
    queryFn: () => session.ask('search', { text: asked }),
    enabled: asked.length > 1,
    staleTime: 0,
  })
  // The device holds what this person read under any access, and only what the one in use opens may be shown
  const open = new Set(rooms.map((room) => room.id))
  return { ...found, asked, messages: (found.data ?? []).filter((message) => open.has(message.room_id)) }
}

export function useChatDevices() {
  return useQuery({ queryKey: useChatKeys().devices, queryFn: ({ signal }) => chatApi.listDevices(signal) })
}

export function usePeople(text: string, beneficiaryId: string | null, onlyCleared: boolean, enabled = true) {
  const search = useSettled(text)
  return useQuery({
    queryKey: useChatKeys().people(search, beneficiaryId, onlyCleared),
    queryFn: ({ signal }) => chatApi.findPeople({ search, beneficiaryId, onlyCleared }, signal),
    enabled,
  })
}

export function useCustodians(enabled: boolean) {
  return useQuery({ queryKey: useChatKeys().custodians, queryFn: ({ signal }) => chatApi.listCustodians(signal), enabled })
}

export function useReports(status: ReportStatus | null) {
  const list = useInfiniteQuery({
    queryKey: useChatKeys().reports(status ?? 'all'),
    ...paged((cursor, signal) => chatApi.listReports(status, cursor, signal)),
  })
  return { list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

export function useReferrals(reportId: string) {
  return useQuery({ queryKey: useChatKeys().referrals(reportId), queryFn: ({ signal }) => chatApi.listReferrals(reportId, signal) })
}

export function useChannelPolicies() {
  return useQuery({ queryKey: useChatKeys().policies, queryFn: ({ signal }) => chatApi.listPolicies(signal) })
}
