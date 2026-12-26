import type { ReactNode } from 'react'
import { failureOf, isNoLongerOpen, wordsFor } from '@/lib/records/failures'
import { LoadFailure } from './parts'

interface Query<T> {
  data: T | undefined
  error: unknown
  isPending: boolean
  isFetching: boolean
  refetch: () => unknown
}

interface Props<T> {
  query: Query<T>
  /** How it is named in a sentence, for example "The charter". */
  what: string
  children: (data: T) => ReactNode
}

/** Waits for an answer. Once it is closed to this person, nothing of an earlier copy stays on screen. */
export function Loaded<T>({ query, what, children }: Readonly<Props<T>>) {
  if (query.isPending) return <p className="text-sm text-ink-soft">Loading…</p>
  if (query.error !== null && (query.data === undefined || isNoLongerOpen(query.error))) {
    const { message } = failureOf(query.error, `${what} could not be loaded. Try again shortly.`, wordsFor('page'))
    return <LoadFailure message={message} retry={query.refetch} busy={query.isFetching} />
  }
  return query.data === undefined ? null : children(query.data)
}
