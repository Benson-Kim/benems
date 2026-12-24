import { useEffect, useId, useRef, useState, type SubmitEvent } from 'react'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { BeneficiaryFinder } from '@/components/beneficiary/BeneficiaryFinder'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { TextArea } from '@/components/ui/TextArea'
import { useRecordAction } from '@/components/ui/useRecordAction'
import { formatDate } from '@/lib/dates'
import { errorText } from '@/lib/errors'
import { inputClass, labelClass } from '@/lib/formStyles'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { localDay, localTime } from '@/lib/serverRecords'
import {
  changeInbox,
  fetchConversation,
  fetchThreads,
  maxBody,
  maxSubject,
  postMessage,
  startThread,
  type Mailbox,
  type Thread,
} from '@/features/messages/serverThreads'

const when = (timestamp: string) => `${formatDate(localDay(timestamp))}, ${localTime(timestamp)}`

const conflictText = 'This conversation changed. The latest messages are shown.'
const threadQueries = [['threads']]

function LoadError({ error, fallback, busy, onRetry }: Readonly<{ error: unknown; fallback: string; busy: boolean; onRetry: () => void }>) {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <p role="alert" className="text-sm text-danger">{errorText(error, fallback)}</p>
      <Button size="sm" disabled={busy} onClick={onRetry}>
        {busy ? 'Trying again…' : 'Try again'}
      </Button>
    </div>
  )
}

function NoticeLine({ notice }: Readonly<{ notice: { tone: 'status' | 'alert'; text: string } | null }>) {
  if (!notice) return null
  return (
    <p role={notice.tone} className={`text-sm ${notice.tone === 'alert' ? 'text-danger' : 'text-ink-soft'}`}>
      {notice.text}
    </p>
  )
}

function ThreadView({
  mailbox,
  thread,
  canWrite,
  onClose,
}: Readonly<{ mailbox: Mailbox; thread: Thread; canWrite: boolean; onClose: () => void }>) {
  const queryClient = useQueryClient()
  const fieldId = useId()
  const [body, setBody] = useState('')
  const { notice, act, busy } = useRecordAction(conflictText, null, threadQueries)
  const { sendOnce } = useKeyedIdempotency()
  const { data, isLoading, isError, error, isFetching, refetch, hasNextPage, fetchNextPage } = useInfiniteQuery({
    queryKey: ['threads', 'conversation', mailbox, thread.id],
    queryFn: ({ pageParam, signal }) => fetchConversation(mailbox, thread.id, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  })
  const messages = (data?.pages.flatMap((page) => page.items) ?? []).slice().reverse()
  const newest = messages.at(-1)?.id
  const markedRef = useRef('')

  const tracksReading = mailbox.kind === 'own' && canWrite
  useEffect(() => {
    if (!tracksReading || !newest || markedRef.current === newest) return
    markedRef.current = newest
    // Reading still works when this fails; the conversation only stays marked as unread
    sendOnce(['read', newest], (key) => changeInbox(thread.id, { last_read_message_id: newest }, key))
      .then(() => queryClient.invalidateQueries({ queryKey: ['threads', 'list'] }))
      .catch(() => undefined)
  }, [tracksReading, newest, thread.id, queryClient, sendOnce])

  const send = async (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    const text = body.trim()
    if (!text || busy) return
    if (await act(() => sendOnce(['reply', text], (key) => postMessage(mailbox, thread.id, text, key)), 'Your message was sent.')) setBody('')
  }

  const file = async (archived: boolean) => {
    const move = () => sendOnce(['archived', archived], (key) => changeInbox(thread.id, { archived }, key))
    if (await act(move, archived ? 'Conversation archived.' : 'Conversation restored.')) onClose()
  }

  return (
    <section aria-label={thread.subject} className="space-y-4 rounded-xl border border-line bg-surface p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h2 className="text-lg font-semibold text-ink">{thread.subject}</h2>
        <div className="flex gap-2">
          {tracksReading && (
            <Button size="sm" disabled={busy} onClick={() => void file(!thread.archived_at)}>
              {thread.archived_at ? 'Restore' : 'Archive'}
            </Button>
          )}
          <Button size="sm" onClick={onClose}>Back to all</Button>
        </div>
      </div>
      <NoticeLine notice={notice} />
      {isLoading ? (
        <p role="status" className="text-sm text-ink-soft">Loading messages…</p>
      ) : isError && messages.length === 0 ? (
        <LoadError error={error} fallback="This conversation could not be loaded." busy={isFetching} onRetry={() => void refetch()} />
      ) : (
        <>
          {hasNextPage && (
            <Button size="sm" disabled={isFetching} onClick={() => void fetchNextPage()}>
              Show earlier messages
            </Button>
          )}
          <ol className="space-y-3">
            {messages.map((m) => (
              <li key={m.id} className={`max-w-prose rounded-lg px-4 py-3 ${m.is_mine ? 'ml-auto bg-action/10' : 'bg-surface-muted'}`}>
                <p className="text-xs text-ink-soft">
                  {m.is_mine ? 'You' : m.author_name || (m.from_staff ? 'KenyaHELP staff' : 'Graduate')}, {when(m.created_at)}
                </p>
                <p className="mt-1 whitespace-pre-wrap break-words text-sm text-ink">{m.body}</p>
              </li>
            ))}
          </ol>
        </>
      )}
      {canWrite && (
        <form onSubmit={(e) => void send(e)} className="space-y-3">
          <label htmlFor={fieldId} className={labelClass}>Reply</label>
          <TextArea id={fieldId} value={body} maxLength={maxBody} disabled={busy} onChange={(e) => setBody(e.target.value)} />
          <Button type="submit" variant="primary" disabled={busy || !body.trim()}>
            {busy ? 'Sending…' : 'Send'}
          </Button>
        </form>
      )}
    </section>
  )
}

function NewConversation({
  mailbox,
  onClose,
  onStarted,
}: Readonly<{ mailbox: Mailbox; onClose: () => void; onStarted: (thread: Thread) => void }>) {
  const formId = useId()
  const [graduate, setGraduate] = useState<{ id: string; name: string } | null>(null)
  const beneficiaryId = graduate?.id ?? ''
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const { notice, act, busy } = useRecordAction(conflictText, null, threadQueries)
  const { sendOnce } = useKeyedIdempotency()

  const submit = async (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (busy) return
    const missing =
      mailbox.kind === 'staff' && !beneficiaryId ? 'Choose the graduate to write to.' : !subject.trim() ? 'Enter a subject.' : !body.trim() ? 'Write a message.' : null
    setProblem(missing)
    if (missing) return
    let started: Thread | null = null
    const ok = await act(async () => {
      started = await sendOnce([beneficiaryId, subject.trim(), body.trim()], (key) =>
        startThread(mailbox, { subject, body, beneficiaryId }, key),
      )
    }, 'Your message was sent.')
    if (ok && started) onStarted(started)
  }

  return (
    <SidePanel
      open
      onClose={() => {
        if (!busy) onClose()
      }}
      title="New conversation"
      footer={
        <>
          <Button disabled={busy} onClick={onClose}>Cancel</Button>
          <Button type="submit" form={formId} variant="primary" disabled={busy}>{busy ? 'Sending…' : 'Send'}</Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={(e) => void submit(e)} className="space-y-4">
        {problem ? <p role="alert" className="text-sm text-danger">{problem}</p> : <NoticeLine notice={notice} />}
        {mailbox.kind === 'staff' && (
          <div className="space-y-1.5">
            <p className={labelClass}>Graduate</p>
            {graduate ? (
              <div className="flex items-center justify-between gap-3 text-sm text-ink">
                {graduate.name}
                <Button size="sm" disabled={busy} onClick={() => setGraduate(null)}>Change</Button>
              </div>
            ) : (
              <BeneficiaryFinder label="Find a graduate" stage="Graduate" onPick={setGraduate} />
            )}
          </div>
        )}
        <label className="block space-y-1.5">
          <span className={labelClass}>Subject</span>
          <input className={inputClass} value={subject} maxLength={maxSubject} disabled={busy} onChange={(e) => setSubject(e.target.value)} />
        </label>
        <label className="block space-y-1.5">
          <span className={labelClass}>Message</span>
          <TextArea value={body} maxLength={maxBody} rows={5} disabled={busy} onChange={(e) => setBody(e.target.value)} />
        </label>
      </form>
    </SidePanel>
  )
}

/** Conversations held on the server. The caller remounts this with a new key when the mailbox changes. */
export function Conversations({
  mailbox,
  canWrite,
}: Readonly<{ mailbox: Mailbox; canWrite: boolean }>) {
  const [archived, setArchived] = useState(false)
  const [open, setOpen] = useState<Thread | null>(null)
  const [writing, setWriting] = useState(false)
  const { data, isLoading, isError, error, isFetching, refetch, hasNextPage, fetchNextPage } = useInfiniteQuery({
    queryKey: ['threads', 'list', mailbox, archived],
    queryFn: ({ pageParam, signal }) => fetchThreads(mailbox, archived, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  })
  const threads = data?.pages.flatMap((page) => page.items) ?? []

  if (open) return <ThreadView key={open.id} mailbox={mailbox} thread={open} canWrite={canWrite} onClose={() => setOpen(null)} />

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        {canWrite && <Button variant="primary" onClick={() => setWriting(true)}>New conversation</Button>}
        {mailbox.kind === 'own' && (
          <Button aria-pressed={archived} onClick={() => setArchived((shown) => !shown)}>
            {archived ? 'Show current' : 'Show archived'}
          </Button>
        )}
      </div>
      {isLoading ? (
        <p role="status" className="text-sm text-ink-soft">Loading conversations…</p>
      ) : isError && threads.length === 0 ? (
        <LoadError error={error} fallback="Your conversations could not be loaded." busy={isFetching} onRetry={() => void refetch()} />
      ) : threads.length === 0 ? (
        <p className="text-sm text-ink-soft">{archived ? 'No archived conversations.' : 'No conversations yet.'}</p>
      ) : (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {threads.map((thread) => {
            const about = mailbox.kind === 'staff' ? thread.beneficiary_name : undefined
            return (
              <li key={thread.id}>
                <button type="button" onClick={() => setOpen(thread)} className="block w-full px-5 py-3.5 text-left hover:bg-surface-muted">
                  <span className={`block text-sm text-ink ${thread.is_unread ? 'font-semibold' : 'font-medium'}`}>
                    {thread.subject}
                    {thread.is_unread && <span className="ml-2 text-xs text-action">Unread</span>}
                  </span>
                  <span className="block text-xs text-ink-soft">
                    {about && `${about}, `}
                    {when(thread.last_message_at)}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
      {hasNextPage && (
        <Button disabled={isFetching} onClick={() => void fetchNextPage()}>Show more</Button>
      )}
      {writing && (
        <NewConversation
          mailbox={mailbox}
          onClose={() => setWriting(false)}
          onStarted={(thread) => {
            setWriting(false)
            setOpen(thread)
          }}
        />
      )}
    </div>
  )
}
