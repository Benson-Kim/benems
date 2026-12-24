import type { CursorPage } from '../api/types'

type Load<T> = (cursor: string | null, signal: AbortSignal) => Promise<CursorPage<T>>

/** An endless list, read page by page as the person asks for more. */
export const paged = <T>(load: Load<T>) => ({
  queryFn: ({ pageParam, signal }: { pageParam: string | null; signal: AbortSignal }) => load(pageParam, signal),
  initialPageParam: null as string | null,
  getNextPageParam: (page: CursorPage<T>) => page.next_cursor,
})

export const rowsOf = <T>(data: { pages: CursorPage<T>[] } | undefined): T[] => data?.pages.flatMap((page) => page.items) ?? []
