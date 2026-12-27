import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Loaded } from '@/components/records/Loaded'
import { LoadMore } from '@/components/records/parts'
import { SearchInput } from '@/components/ui/SearchInput'
import type { RoomSummary } from '../api/types'
import { useFound, useRooms } from '../hooks/queries'
import { useChat } from '../hooks/useChat'
import { isUnread, ROOM_KINDS, roomName } from '../model/words'
import { When } from './parts'

const rowClass = (isOpen: boolean) => `block px-4 py-3 hover:bg-surface-muted ${isOpen ? 'bg-action/10' : ''}`

function Found({ text, rooms, ownId }: Readonly<{ text: string; rooms: RoomSummary[]; ownId: string }>) {
  const found = useFound(text, rooms)
  if (found.asked.length < 2) return <p className="px-4 py-3 text-sm text-ink-soft">Type at least two letters.</p>
  return (
    <Loaded query={found} what="The search">
      {() =>
        found.messages.length === 0 ? (
          <p className="px-4 py-3 text-sm text-ink-soft">Nothing found in the conversations listed here, as far as this device has read them.</p>
        ) : (
          <ul className="divide-y divide-line">
            {found.messages.map((message) => {
              const room = rooms.find((one) => one.id === message.room_id)
              return (
                <li key={message.id}>
                  <Link to={`/chat/${message.room_id}`} className={rowClass(false)}>
                    <span className="block text-xs text-ink-soft">
                      {room && <bdi>{roomName(room, ownId)}</bdi>}, <When at={message.sent_at} />
                    </span>
                    <span dir="auto" className="line-clamp-2 text-sm text-ink">{message.text}</span>
                  </Link>
                </li>
              )
            })}
          </ul>
        )
      }
    </Loaded>
  )
}

/** The searching is done on this device: the server holds no words of any message. */
export function RoomList({ openId, ownId }: Readonly<{ openId?: string; ownId: string }>) {
  const { stopped } = useChat()
  const { list, rows } = useRooms()
  const [text, setText] = useState('')
  return (
    <nav aria-label="Conversations" className="space-y-3">
      <SearchInput label="Search messages on this device" value={text} placeholder="Search messages" onChange={setText} />
      <div className="overflow-hidden rounded-xl border border-line bg-surface">
        {text.trim() ? (
          <Found text={text} rooms={rows} ownId={ownId} />
        ) : (
          <Loaded query={list} what="Your conversations">
            {() =>
              rows.length === 0 ? (
                <p className="px-4 py-6 text-sm text-ink-soft">You have no conversations yet.</p>
              ) : (
                <ul className="divide-y divide-line">
                  {rows.map((room) => (
                    <li key={room.id}>
                      <Link to={`/chat/${room.id}`} aria-current={room.id === openId ? 'page' : undefined} className={rowClass(room.id === openId)}>
                        <span className="flex items-center justify-between gap-2">
                          <span className={`truncate text-sm text-ink ${isUnread(room) ? 'font-semibold' : 'font-medium'}`}><bdi>{roomName(room, ownId)}</bdi></span>
                          {isUnread(room) && <span className="shrink-0 rounded-full bg-action px-2 py-0.5 text-[11px] font-medium text-white">New</span>}
                        </span>
                        {stopped.includes(room.id) && <span className="block text-xs font-medium text-danger">Stopped on this browser</span>}
                        <span className="block text-xs text-ink-soft">
                          {ROOM_KINDS[room.kind]}, <When at={room.last_activity_at} />
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )
            }
          </Loaded>
        )}
      </div>
      {!text.trim() && <LoadMore list={list} what="conversations" />}
    </nav>
  )
}
