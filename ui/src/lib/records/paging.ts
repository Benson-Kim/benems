import type { CursorPage } from './types'

type Load<P> = (cursor: string | null, signal: AbortSignal) => Promise<P>

/** An endless list, read page by page as the person asks for more. */
export const paged = <P extends CursorPage<unknown>>(load: Load<P>) => ({
  queryFn: ({ pageParam, signal }: { pageParam: string | null; signal: AbortSignal }) => load(pageParam, signal),
  initialPageParam: null as string | null,
  getNextPageParam: (page: P) => page.next_cursor,
})

export const rowsOf = <T>(data: { pages: CursorPage<T>[] } | undefined): T[] => data?.pages.flatMap((page) => page.items) ?? []
