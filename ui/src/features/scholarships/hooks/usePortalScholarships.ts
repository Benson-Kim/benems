import { useMemo } from 'react'
import { useInfiniteQuery, useQuery, useQueryClient, type InfiniteData, type QueryClient } from '@tanstack/react-query'
import { isServerApiMode } from '@/lib/apiMode'
import { scholarshipKeys } from '../api/keys'
import { portalApi, PREVIEW_IS_READ_ONLY } from '../api/portalApi'
import type { ContestInput, PortalAccess, PortalApi, PortalApplication, PortalChange, PortalPage, PortalReceipt, PortalTransition } from '../api/types'
import { PORTAL_WORDS } from '../model/errors'
import { refreshAround } from './refresh'
import { usePreviewChoice } from './usePreviewChoice'
import { useWrite, type Write } from './useWrite'

export type MinePages = InfiniteData<PortalPage, string | null>

export const mineQuery = (api: PortalApi, graduateId: string) => ({
  queryKey: scholarshipKeys.mine(graduateId),
  queryFn: ({ pageParam, signal }: { pageParam: string | null; signal: AbortSignal }) => api.listMine(graduateId, pageParam, signal),
  initialPageParam: null as string | null,
  getNextPageParam: (page: PortalPage) => page.next_cursor,
})

export const awardHistoryQuery = (api: PortalApi, id: string) => ({
  queryKey: scholarshipKeys.awardHistory(id),
  queryFn: ({ pageParam, signal }: { pageParam: string | null; signal: AbortSignal }) => api.awardHistory(id, pageParam, signal),
  initialPageParam: null as string | null,
  getNextPageParam: (page: { next_cursor: string | null }) => page.next_cursor,
})

/** Shows the saved state at once, then reads the page again for everything the receipt does not carry. */
export async function settlePortalWrite(client: QueryClient, graduateId: string, saved: PortalReceipt) {
  const queryKey = scholarshipKeys.mine(graduateId)
  // A read that started before the save would otherwise land after it and put the old state back.
  await client.cancelQueries({ queryKey })
  client.setQueryData<MinePages>(queryKey, (current) =>
    current && {
      ...current,
      pages: current.pages.map((page) => ({
        ...page,
        items: page.items.map((item) =>
          item.id === saved.id ? { ...item, state: saved.state, version: saved.version, current_revision: saved.current_revision } : item,
        ),
      })),
    },
  )
  refreshAround(client)
}

/** One graduate's scholarship page: their own, or one that staff are looking at without being able to change it. */
export function usePortalScholarships() {
  const portal = usePreviewChoice()
  // The server knows whose page a graduate's own account opens, staff or not; the demo asks staff to choose one.
  const isReadable = isServerApiMode || portal.graduateId !== '' || !portal.canPreview
  const list = useInfiniteQuery({
    ...mineQuery(portalApi, portal.graduateId),
    enabled: isReadable,
  })
  const first = list.data?.pages[0]
  const graduateId = portal.graduateId || (first?.graduates[0]?.id ?? '')
  return {
    ...portal,
    graduateId,
    list,
    applications: useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]),
    openCycles: first?.open_cycles ?? [],
    /** There is nobody whose page this could be. */
    isUnlinked: graduateId === '' && (!isReadable || list.isSuccess),
    isPreview: first?.is_preview === true && graduateId !== '',
    /** Until the page says otherwise, it is treated as someone else's. */
    access: { graduateId, isPreview: first?.is_preview !== false } satisfies PortalAccess,
    /** The cache entry these pages live under. */
    cacheId: portal.graduateId,
  }
}

export function usePortalMutations(access: PortalAccess, cacheId: string) {
  const client = useQueryClient()
  const { save, ...form } = useWrite('change your application')

  const change = (write: Pick<Write<PortalReceipt>, 'intent' | 'send' | 'fallback'>, onSaved: () => void) => {
    if (access.isPreview) {
      form.refuse(PREVIEW_IS_READ_ONLY)
      return
    }
    save(
      {
        ...write,
        words: PORTAL_WORDS,
        settle: (saved) => settlePortalWrite(client, cacheId, saved),
        onStale: () => void client.invalidateQueries({ queryKey: scholarshipKeys.mine(cacheId) }),
      },
      onSaved,
    )
  }

  return {
    ...form,
    start: (input: { cycle_id: string; course_label: string }, onSaved: () => void) =>
      change(
        {
          intent: ['start', access.graduateId, input],
          send: (key) => portalApi.start(access, input, { key }),
          fallback: 'Your application could not be saved. Try again.',
        },
        onSaved,
      ),
    revise: ({ id, version }: PortalApplication, input: PortalChange, onSaved: () => void) =>
      change(
        {
          intent: ['revise', id, version, input],
          send: (key) => portalApi.revise(access, id, input, { key, version }),
          fallback: 'Your change could not be saved. Try again.',
        },
        onSaved,
      ),
    move: ({ id, version }: PortalApplication, step: PortalTransition, onSaved: () => void) =>
      change(
        {
          intent: ['move', id, version, step],
          send: (key) => portalApi.move(access, id, step, { key, version }),
          fallback: step.action === 'SUBMIT' ? 'Your application could not be sent. Try again.' : 'Your application could not be withdrawn. Try again.',
        },
        onSaved,
      ),
  }
}

export function useAwardHistory(id: string) {
  const list = useInfiniteQuery(awardHistoryQuery(portalApi, id))
  return { list, steps: useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]) }
}

export const useEligibility = (id: string) =>
  useQuery({ queryKey: scholarshipKeys.eligibility(id), queryFn: ({ signal }) => portalApi.getEligibility(id, signal) })

export function useContest(access: PortalAccess, id: string) {
  const client = useQueryClient()
  const { save, ...form } = useWrite('ask for your result to be looked at again')
  const reload = () => client.invalidateQueries({ queryKey: scholarshipKeys.eligibility(id) })
  return {
    ...form,
    contest: (input: ContestInput, onSaved: () => void) =>
      save(
        {
          intent: ['contest', id, input],
          send: (key) => portalApi.contest(access, id, input, { key }),
          settle: reload,
          onStale: () => void reload(),
          fallback: 'Your request could not be sent. Try again.',
          words: { stale: 'Your result changed while you had this open, so nothing was sent. Read the latest result, then try again.', closed: PORTAL_WORDS.closed },
        },
        onSaved,
      ),
  }
}
