import { useEffect, useRef, useState, type ReactNode } from 'react'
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

interface OpenRoomProps {
  room: Room
  ownId: string
  aboveMessages?: (room: Room) => ReactNode
  onLeft: () => void
}

function OpenRoom({ room, ownId, aboveMessages, onLeft }: Readonly<OpenRoomProps>) {
  const { isForked } = useChat()
  const following = useFollowing(room.id)
  const others = room.people.filter((person) => person.user_id !== ownId)
  const keys = usePeopleKeys(others.map((person) => person.user_id))
  const [comparing, setComparing] = useState<{ id: string; name: string } | null>(null)
  const [showsPeople, setShowsPeople] = useState(false)
  const [reporting, setReporting] = useState<{ message?: ShownMessage } | null>(null)
  const changed = others.filter((person) => keys.data?.some((one) => one.user_id === person.user_id && one.standing === 'changed'))
  const mustAccept = keys.data?.some((one) => one.must_accept) ?? false
  const compare = (person: { id: string; name: string }) => {
    setShowsPeople(false)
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
          <Button size="sm" onClick={() => setShowsPeople(true)}>
            <Users className="size-4" aria-hidden="true" /> People ({room.people.length})
          </Button>
          <Button size="sm" onClick={() => setReporting({})}>
            Raise a concern
          </Button>
        </div>
      </header>

      {(changed.length > 0 || following.isError || room.is_paused) && (
        <div className="space-y-3 p-4 pb-0">
          {changed.map(({ user_id, name }) => {
            const person = { id: user_id, name: name || 'Someone' }
            return <KeyChangeBanner key={user_id} person={person} wasCompared={keys.data?.some((one) => one.user_id === user_id && one.must_accept) ?? false} onCompare={() => compare(person)} />
          })}
          {room.is_paused && <p className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">Nobody can write here until two vetted adults are watching over the conversation.</p>}
          {following.isError && (
            <LoadFailure message={errorText(following.error, 'New messages could not be read. Try again.')} retry={following.refetch} busy={following.isFetching} />
          )}
        </div>
      )}

      {aboveMessages?.(room)}
      <Messages room={room} ownId={ownId} onReport={(message) => setReporting({ message })} />
      {!room.is_paused && !isForked && <Composer roomId={room.id} mustAccept={mustAccept} />}

      {showsPeople && <PeopleDrawer room={room} ownId={ownId} onCompare={compare} onLeft={onLeft} onClose={() => setShowsPeople(false)} />}
      {comparing && <SafetyNumberDialog person={comparing} onClose={() => setComparing(null)} />}
      {reporting && <ReportDrawer room={room} message={reporting.message} ownId={ownId} onClose={() => setReporting(null)} />}
    </section>
  )
}

/** A conversation's messages and the place to write, beside something else on the page. */
export function RoomChat({ room }: Readonly<{ room: Room }>) {
  const { ownId, isForked } = useChat()
  const following = useFollowing(room.id)
  const [reported, setReported] = useState<ShownMessage | null>(null)
  return (
    <>
      {following.isError && (
        <div className="p-4 pb-0">
          <LoadFailure message={errorText(following.error, 'New messages could not be read. Try again.')} retry={following.refetch} busy={following.isFetching} />
        </div>
      )}
      <Messages room={room} ownId={ownId} onReport={setReported} />
      {!room.is_paused && !isForked && <Composer roomId={room.id} />}
      {reported && <ReportDrawer room={room} message={reported} ownId={ownId} onClose={() => setReported(null)} />}
    </>
  )
}

export function RoomView({ roomId, aboveMessages, onLeft }: Readonly<Omit<OpenRoomProps, 'room' | 'ownId'> & { roomId: string }>) {
  const { ownId } = useChat()
  return (
    <Loaded query={useRoom(roomId)} what="The conversation">
      {(room) => <OpenRoom room={room} ownId={ownId} aboveMessages={aboveMessages} onLeft={onLeft} />}
    </Loaded>
  )
}
