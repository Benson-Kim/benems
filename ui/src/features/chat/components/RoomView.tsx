import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Users } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Loaded } from '@/components/records/Loaded'
import { LoadFailure } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { errorText } from '@/lib/errors'
import type { Room } from '../api/types'
import { useFollowing, useMarkRead, useMessages, usePeopleKeys, useRoom } from '../hooks/queries'
import { useChat } from '../hooks/useChat'
import type { RoomNote, ShownMessage } from '../model/workerProtocol'
import { linesOf, nameIn, ROOM_KINDS, roomName } from '../model/words'
import { Composer } from './Composer'
import { KeyChangeBanner } from './KeyChangeBanner'
import { MessageBubble } from './MessageBubble'
import { PeopleDrawer } from './PeopleDrawer'
import { ReportDrawer } from './ReportDrawer'
import { SafetyNumberDialog } from './SafetyNumberDialog'
import { When } from './parts'

function Note({ note, room, ownId }: Readonly<{ note: RoomNote; room: Room; ownId: string }>) {
  return linesOf(note, room, ownId).map(({ name, text }, at) => (
    <li key={at} className="mx-auto max-w-prose text-center text-xs text-ink-soft">
      {name !== null && <bdi>{name}</bdi>} {text}, <When at={note.at} />
    </li>
  ))
}

function Messages({ room, ownId, onReport }: Readonly<{ room: Room; ownId: string; onReport: (message: ShownMessage) => void }>) {
  const { list, messages, entries, lastRead } = useMessages(room.id)
  const newest = messages.at(-1)
  const end = useRef<HTMLDivElement>(null)
  useMarkRead(room, lastRead)
  const newestId = newest?.id
  useEffect(() => {
    if (newestId) end.current?.scrollIntoView({ block: 'nearest' })
  }, [newestId])
  return (
    <div className="max-h-[60vh] min-h-64 grow space-y-3 overflow-y-auto p-4">
      <Loaded query={list} what="The messages on this device">
        {() => (
          <>
            {messages.length === 0 && <p className="text-sm text-ink-soft">No messages yet. What was written before this browser joined cannot be shown here.</p>}
            {list.hasNextPage && (
              <Button size="sm" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
                {list.isFetchingNextPage ? 'Loading…' : 'Show earlier messages'}
              </Button>
            )}
            {entries.length > 0 && (
              <ol aria-label="Messages" className="space-y-3">
                {entries.map((entry) =>
                  entry.kind === 'note' ? (
                    <Note key={`note-${entry.seq}`} note={entry.note} room={room} ownId={ownId} />
                  ) : (
                    <MessageBubble
                      key={entry.message.id}
                      message={entry.message}
                      isMine={entry.message.sender_user_id === ownId}
                      by={nameIn(room, entry.message.sender_user_id)}
                      onReport={() => onReport(entry.message)}
                    />
                  ),
                )}
              </ol>
            )}
          </>
        )}
      </Loaded>
      <div ref={end} />
    </div>
  )
}

function OpenRoom({ room, ownId, onLeft }: Readonly<{ room: Room; ownId: string; onLeft: () => void }>) {
  const { isForked, stopped } = useChat()
  const isStopped = stopped.includes(room.id)
  const following = useFollowing(room.id)
  const others = room.people.filter((person) => person.user_id !== ownId)
  const keys = usePeopleKeys(others.map((person) => person.user_id))
  const [comparing, setComparing] = useState<{ id: string; name: string } | null>(null)
  const [people, setPeople] = useState<'closed' | 'open' | 'leaving'>('closed')
  const [reporting, setReporting] = useState<{ message?: ShownMessage } | null>(null)
  const changed = others.filter((person) => keys.data?.some((one) => one.user_id === person.user_id && one.standing === 'changed'))
  const mustAccept = keys.data?.some((one) => one.must_accept) ?? false
  const compare = (person: { id: string; name: string }) => {
    setPeople('closed')
    setComparing(person)
  }

  return (
    <section aria-label={roomName(room, ownId)} className="flex flex-col rounded-xl border border-line bg-surface">
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-line p-4">
        <div className="space-y-1">
          <Link to="/chat" className="inline-flex items-center gap-1.5 text-sm font-medium text-action lg:hidden">
            <ArrowLeft className="size-4" aria-hidden="true" /> All conversations
          </Link>
          <h2 className="wrap-break-word text-lg font-semibold text-ink">
            <bdi>{roomName(room, ownId)}</bdi>
          </h2>
          <p className="text-xs text-ink-soft">{ROOM_KINDS[room.kind]}, end-to-end encrypted</p>
        </div>
        <div className="flex gap-2">
          <Button size="sm" onClick={() => setPeople('open')}>
            <Users className="size-4" aria-hidden="true" /> People ({room.people.length})
          </Button>
          <Button size="sm" onClick={() => setReporting({})}>
            Raise a concern
          </Button>
        </div>
      </header>

      {(changed.length > 0 || following.isError || isStopped || room.is_paused) && (
        <div className="space-y-3 p-4 pb-0">
          {isStopped && (
            <div className="space-y-3 rounded-lg border border-danger/30 bg-danger/10 p-4 text-sm text-danger">
              <p role="alert">
                Someone in the conversation “<bdi>{roomName(room, ownId)}</bdi>” saw another list of device keys than this browser did. Nothing is sent or read here. Your other
                conversations go on. To go on with these people, leave this conversation and start a new one. If this happens in more than one conversation, stop writing and tell
                KenyaHELP in person or by phone.
              </p>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" onClick={() => setPeople('leaving')}>
                  Leave this conversation
                </Button>
                <Button size="sm" disabled={following.isFetching} onClick={() => void following.refetch()}>
                  {following.isFetching ? 'Trying again…' : 'Try again'}
                </Button>
              </div>
            </div>
          )}
          {changed.map(({ user_id, name }) => {
            const person = { id: user_id, name: name || 'Someone' }
            return <KeyChangeBanner key={user_id} person={person} wasCompared={keys.data?.some((one) => one.user_id === user_id && one.must_accept) ?? false} onCompare={() => compare(person)} />
          })}
          {room.is_paused && <p className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">Nobody can write here until two vetted adults are watching over the conversation.</p>}
          {following.isError && !isStopped && (
            <LoadFailure message={errorText(following.error, 'New messages could not be read. Try again.')} retry={following.refetch} busy={following.isFetching} />
          )}
        </div>
      )}

      <Messages room={room} ownId={ownId} onReport={(message) => setReporting({ message })} />
      {!room.is_paused && !isForked && !isStopped && <Composer roomId={room.id} mustAccept={mustAccept} />}

      {people !== 'closed' && (
        <PeopleDrawer room={room} ownId={ownId} isLeaving={people === 'leaving'} onCompare={compare} onLeft={onLeft} onClose={() => setPeople('closed')} />
      )}
      {comparing && <SafetyNumberDialog person={comparing} onClose={() => setComparing(null)} />}
      {reporting && <ReportDrawer room={room} message={reporting.message} ownId={ownId} onClose={() => setReporting(null)} />}
    </section>
  )
}

export function RoomView({ roomId, onLeft }: Readonly<{ roomId: string; onLeft: () => void }>) {
  const { ownId } = useChat()
  return (
    <Loaded query={useRoom(roomId)} what="The conversation">
      {(room) => <OpenRoom room={room} ownId={ownId} onLeft={onLeft} />}
    </Loaded>
  )
}
