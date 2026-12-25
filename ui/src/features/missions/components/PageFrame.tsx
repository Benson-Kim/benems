import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { formatDate } from '@/lib/dates'
import type { FailureWords } from '@/lib/records/failures'
import type { ProgrammeEvent } from '../api/types'
import { isNoLongerOpen, loadFailure } from '../model/errors'
import { ErrorNote, LoadFailure } from './parts'

export function BackLink({ to, children }: Readonly<{ to: string; children: ReactNode }>) {
  return (
    <Link to={to} className="inline-flex items-center gap-1.5 text-sm font-medium text-action">
      <ArrowLeft className="size-4" aria-hidden="true" /> {children}
    </Link>
  )
}

interface RecordQuery<T> {
  data: T | undefined
  error: unknown
  isPending: boolean
  isFetching: boolean
  refetch: () => unknown
}

interface Props<T> {
  query: RecordQuery<T>
  back: { to: string; label: string }
  /** How the record is named in a sentence, for example "The mission trip". */
  what: string
  words: FailureWords
  children: (record: T) => ReactNode
}

/** A page about one record. Once the record is closed to this person, nothing of an earlier copy stays on screen. */
export function RecordPage<T>({ query, back, what, words, children }: Readonly<Props<T>>) {
  const isClosed = isNoLongerOpen(query.error)
  const isShown = query.data !== undefined && !isClosed
  return (
    <div className="animate-content-in space-y-6">
      <BackLink to={back.to}>{back.label}</BackLink>
      {query.isPending && <p className="text-sm text-ink-soft">Loading…</p>}
      {isClosed && <ErrorNote message={words.closed} />}
      {!isClosed && query.error !== null && <LoadFailure message={loadFailure(query.error, what, words)} retry={query.refetch} busy={query.isFetching} />}
      {isShown && children(query.data as T)}
    </div>
  )
}

export function ArchivedNote({ event }: Readonly<{ event: ProgrammeEvent }>) {
  if (!event.archived_at) return null
  return (
    <p className="rounded-xl border border-warning/40 bg-warning/10 px-4 py-3 text-sm text-ink">
      Archived on {formatDate(event.archived_at)}. It cannot be changed until it is restored.
      {event.archive_reason && ` Reason: ${event.archive_reason}`}
    </p>
  )
}
