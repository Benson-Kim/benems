import { useState, type ReactNode } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Flag, Plus } from 'lucide-react'
import { PageHeading } from '@/components/records/PageHeading'
import { Button } from '@/components/ui/Button'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import type { Room } from '../api/types'
import { useChat } from '../hooks/useChat'
import { ChatGate } from './ChatGate'
import { NewRoomDrawer } from './NewRoomDrawer'
import { ReportDrawer } from './ReportDrawer'
import { RoomList } from './RoomList'
import { RoomView } from './RoomView'

interface Props {
  /** What other features offer in an open conversation, for example its calls. */
  aboveMessages?: (room: Room) => ReactNode
}

function Conversations({ roomId, aboveMessages }: Readonly<Props & { roomId?: string }>) {
  const user = useSignedInUser()
  const { ownId, isLive } = useChat()
  const navigate = useNavigate()
  const [isStarting, setIsStarting] = useState(false)
  const [isReporting, setIsReporting] = useState(false)
  return (
    <div className="space-y-4">
      <div className={`flex-wrap items-center gap-2 ${roomId ? 'hidden lg:flex' : 'flex'}`}>
        {can(user, 'chat.openRoom') && (
          <Button variant="primary" onClick={() => setIsStarting(true)}>
            <Plus className="size-4" aria-hidden="true" /> New conversation
          </Button>
        )}
        <Button onClick={() => setIsReporting(true)}>
          <Flag className="size-4" aria-hidden="true" /> Raise a concern
        </Button>
        {!isLive && (
          <p role="status" className="text-xs text-ink-soft">
            New messages may take a few seconds to appear.
          </p>
        )}
      </div>
      <div className="grid gap-4 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <div className={roomId ? 'hidden lg:block' : undefined}>
          <RoomList openId={roomId} ownId={ownId} />
        </div>
        {roomId ? (
          <RoomView key={roomId} roomId={roomId} aboveMessages={aboveMessages} onLeft={() => void navigate('/chat')} />
        ) : (
          <p className="hidden rounded-xl border border-dashed border-line p-10 text-center text-sm text-ink-soft lg:block">Choose a conversation.</p>
        )}
      </div>
      {isStarting && (
        <NewRoomDrawer
          onClose={() => setIsStarting(false)}
          onOpened={(id) => {
            setIsStarting(false)
            void navigate(`/chat/${id}`)
          }}
        />
      )}
      {isReporting && <ReportDrawer ownId={ownId} onClose={() => setIsReporting(false)} />}
    </div>
  )
}

export function ChatPage({ aboveMessages }: Readonly<Props>) {
  const { roomId } = useParams()
  return (
    <div className="space-y-6">
      <PageHeading title="Conversations">Encrypted messages between you and the people you work with.</PageHeading>
      <ChatGate>
        <Conversations roomId={roomId} aboveMessages={aboveMessages} />
      </ChatGate>
    </div>
  )
}
