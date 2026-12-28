import { useEffect, type ReactNode } from 'react'
import { DoorOpen, Hourglass, PhoneOff, TriangleAlert } from 'lucide-react'
import { useParams } from 'react-router-dom'
import { Loaded } from '@/components/records/Loaded'
import { ErrorNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { buttonClass } from '@/lib/buttonStyles'
import { ChatGate, RoomDonorNotice, useChat, useRoom, type Room } from '@/features/chat'
import type { Call } from '../api/types'
import { useCallConnection } from '../hooks/useCallConnection'
import { useCall } from '../hooks/useCalls'
import { isAtCall, roomAddress, wasOpenedAsCall } from '../model/address'
import { callName, endingOf } from '../model/words'
import { InCall } from './InCall'
import { Panel } from './parts'
import { Planned, PreJoin } from './PreJoin'

/** A plain link, so the page that opens next no longer has the rights of a call. */
const BackToRoom = ({ roomId }: Readonly<{ roomId: string }>) => (
  <a href={roomAddress(roomId)} className={buttonClass('secondary')}>
    Back to the conversation
  </a>
)

function Framed({ call, room, children }: Readonly<{ call: Call; room: Room | undefined; children: ReactNode }>) {
  return (
    <div className="space-y-6">
      <header className="mx-auto flex max-w-xl flex-wrap items-center justify-between gap-3">
        <h1 className="wrap-break-word text-2xl font-bold text-ink">{callName(call)}</h1>
        <BackToRoom roomId={call.room_id} />
      </header>
      {room && (
        <div className="mx-auto max-w-xl empty:hidden">
          <RoomDonorNotice room={room} />
        </div>
      )}
      {children}
    </div>
  )
}

function OpenCall({ call, deviceId, ownId }: Readonly<{ call: Call; deviceId: string; ownId: string }>) {
  const { connection, canJoin, ...state } = useCallConnection(call, deviceId)
  const room = useRoom(call.room_id)
  const { phase } = state
  const again = (label: string) => (
    <Button variant="primary" onClick={() => void connection.leave().then(() => connection.join({ microphone: false, camera: false }, false))}>
      {label}
    </Button>
  )

  if (phase.kind === 'inside' || phase.kind === 'reconnecting') return <InCall call={call} room={room.data} state={state} connection={connection} />

  const screen = () => {
    if (phase.kind === 'over' || call.state === 'ended') {
      return (
        <Panel icon={PhoneOff} title="The call is over for you">
          <p role="status" className="text-sm text-ink">
            {phase.kind === 'over' ? phase.message : endingOf(call)}
          </p>
        </Panel>
      )
    }
    if (phase.kind === 'failed') {
      return (
        <Panel icon={TriangleAlert} title="You are not in the call">
          <ErrorNote message={phase.message} />
          {again('Try again')}
        </Panel>
      )
    }
    if (phase.kind === 'left') {
      return (
        <Panel icon={DoorOpen} title="You left the call">
          <p role="status" className="text-sm text-ink-soft">
            It goes on without you. You come back with your microphone and camera off.
          </p>
          {again('Join again')}
        </Panel>
      )
    }
    if (phase.kind === 'waiting') {
      const isForSupervisors = call.me?.state === 'waiting_for_supervisors'
      return (
        <Panel icon={Hourglass} title={isForSupervisors ? 'Waiting for two vetted adults' : 'You are in the waiting room'}>
          <p role="status" className="text-sm text-ink">
            {isForSupervisors ? 'The call opens by itself once both are there.' : 'A host of the call lets you in. Nobody can see or hear you until then.'}
          </p>
          <Button onClick={() => void connection.leave()}>Stop waiting</Button>
        </Panel>
      )
    }
    if (call.state === 'scheduled') return <Planned call={call} ownId={ownId} />
    return <PreJoin call={call} canJoin={canJoin} isJoining={phase.kind === 'joining'} onJoin={(wanted, hasAgreed) => void connection.join(wanted, hasAgreed)} />
  }
  return (
    <Framed call={call} room={room.data}>
      {screen()}
    </Framed>
  )
}

function CallOf({ callId }: Readonly<{ callId: string }>) {
  const { phase, ownId } = useChat()
  const query = useCall(callId)
  if (phase.kind !== 'ready') return null
  return (
    <Loaded query={query} what="The call">
      {(call) => <OpenCall call={call} deviceId={phase.deviceId} ownId={ownId} />}
    </Loaded>
  )
}

export function CallPage() {
  const { callId = '' } = useParams()
  const isReady = wasOpenedAsCall()
  useEffect(() => {
    if (!isReady) window.location.reload()
  }, [isReady])
  useEffect(
    () => () => {
      if (!isAtCall()) window.location.reload()
    },
    [],
  )
  if (!isReady) {
    return (
      <p role="status" className="text-sm text-ink-soft">
        Opening the call…
      </p>
    )
  }
  return (
    <ChatGate>
      <CallOf key={callId} callId={callId} />
    </ChatGate>
  )
}
