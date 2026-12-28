import { useId, useState, type ReactNode } from 'react'
import { Hand, MessageSquare, Mic, MicOff, MonitorUp, PhoneOff, ShieldAlert, ShieldCheck, Users, Video, VideoOff, Volume2 } from 'lucide-react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { ErrorNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { RoomChat, RoomDonorNotice, type Room } from '@/features/chat'
import type { CallConnection, CallSnapshot } from '../api/callConnection'
import type { LineQuality, Source } from '../api/media'
import type { Call } from '../api/types'
import { useCallSteps } from '../hooks/useCalls'
import { useSecondsLeft } from '../hooks/useScreen'
import { callName, isEncrypted, isInside, isSilent, leadsCall } from '../model/words'
import { Notice, Panel, Protection } from './parts'
import { PeoplePanel } from './PeoplePanel'
import { RecordingPanel } from './RecordingPanel'
import { Sounds, Tiles } from './Tiles'

const LINES: Record<LineQuality, string> = { good: 'Good connection', poor: 'Poor connection', lost: 'Connection lost', unknown: '' }

function SafetyCode({ code, deviceCount }: Readonly<{ code: readonly string[]; deviceCount: number }>) {
  const [isOpen, setIsOpen] = useState(false)
  return (
    <>
      <Button size="sm" onClick={() => setIsOpen(true)}>
        <ShieldCheck className="size-4" aria-hidden="true" /> Safety code
        <span className="font-mono tabular-nums">{code.join(' ')}</span>
      </Button>
      <Modal open={isOpen} onClose={() => setIsOpen(false)} title="Safety code of this call" size="sm">
        <div className="space-y-3 text-sm text-ink">
          <p className="text-center font-mono text-2xl tabular-nums">{code.join(' ')}</p>
          <p>Read it aloud to each other. The same numbers mean that everyone has the same keys.</p>
          <p>
            {deviceCount} {deviceCount === 1 ? 'device has' : 'devices have'} these keys. The numbers do not say whose they are, so check the devices in the conversation too.
          </p>
          <p className="text-ink-soft">It changes whenever someone joins the conversation or is taken out. If yours stays different, leave the call and tell KenyaHELP.</p>
        </div>
      </Modal>
    </>
  )
}

function PauseScreen({ until }: Readonly<{ until: string | null }>) {
  const left = useSecondsLeft(until)
  return (
    <Panel icon={ShieldCheck} title="This call is paused">
      <p className="text-sm text-ink">
        Fewer than two vetted adults are watching over it. Nobody can be seen or heard until a second one is back.
      </p>
      {left !== null && (
        <p role="timer" className="text-sm text-ink-soft">
          {left > 0 ? `The call ends in ${left} ${left === 1 ? 'second' : 'seconds'} if nobody comes.` : 'Waiting for the server…'}
        </p>
      )}
    </Panel>
  )
}

const UntrustedScreen = ({ reason }: Readonly<{ reason: string }>) => (
  <Panel icon={ShieldAlert} title="This device sends and plays nothing">
    <p role="alert" className="text-sm text-ink">
      {reason}
    </p>
  </Panel>
)

interface ControlProps {
  label: string
  isOn: boolean
  disabled?: boolean
  onClick: () => void
  children: ReactNode
}

function Control({ label, isOn, disabled, onClick, children }: Readonly<ControlProps>) {
  return (
    <Button size="lg" variant={isOn ? 'primary' : 'secondary'} aria-pressed={isOn} disabled={disabled} onClick={onClick}>
      {children}
      <span className="max-sm:sr-only">{label}</span>
    </Button>
  )
}

/** Why something cannot be switched on, or null when it can. */
function whyClosed(source: Source, call: Call, allowed: ReadonlySet<Source> | null): string | null {
  if (allowed === null || allowed.has(source)) return null
  if (source === 'microphone' && call.me?.is_muted_by_host) return 'A host muted you. Raise your hand to ask to speak.'
  if (call.stage_mode && !call.me?.is_on_stage && !leadsCall(call.me)) return 'Only people on stage can speak. Raise your hand to ask.'
  if (source === 'camera' && !call.camera_allowed) return 'The host has switched cameras off for this call.'
  if (source === 'screen' && !call.screen_share_allowed) return 'The host has switched screen sharing off for this call.'
  return null
}

interface Props {
  call: Call
  room: Room | undefined
  state: CallSnapshot
  connection: CallConnection
}

type Side = 'people' | 'chat'

export function InCall({ call, room, state, connection }: Readonly<Props>) {
  const { isOn, allowed, isHeld, isPaused, distrust, wasSilenced, isSoundOnly, isSoundBlocked, people, streams, problem, quality, phase } = state
  const steps = useCallSteps(call)
  const sideId = useId()
  const [side, setSide] = useState<Side | null>(null)
  const [isAskingToShare, setIsAskingToShare] = useState(false)
  const [isAskingToEnd, setIsAskingToEnd] = useState(false)
  const { me } = call
  const leads = leadsCall(me)
  const isAway = phase.kind === 'reconnecting'
  const toggle = (next: Side) => setSide((shown) => (shown === next ? null : next))
  const closed = [...new Set((['microphone', 'camera', 'screen'] as const).flatMap((source) => whyClosed(source, call, allowed) ?? []))]
  const isQuiet = isSilent(state)
  const isShut = (source: Source) => !isOn[source] && (isQuiet || (isAway ? source === 'screen' : !allowed?.has(source)))
  const isShowing = streams.some((stream) => stream.isLocal && stream.source === 'screen')
  const waiting = call.people.filter((person) => person.state === 'waiting_room').length
  const hands = call.people.filter((person) => isInside(person) && person.hand_raised).length
  const stopSharing = (
    <Button size="sm" variant="danger" onClick={() => void connection.switch('screen', false)}>
      Stop sharing
    </Button>
  )

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 className="wrap-break-word text-2xl font-bold text-ink">{callName(call)}</h1>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <Protection isEncrypted={isEncrypted(call)} />
            {LINES[quality] && <p className={`text-xs ${quality === 'good' ? 'text-ink-soft' : 'font-medium text-warning'}`}>{LINES[quality]}</p>}
          </div>
        </div>
        {state.safetyCode && <SafetyCode code={state.safetyCode} deviceCount={state.deviceCount} />}
      </header>

      <div className="space-y-2">
        <div role="status" aria-atomic="false" className="space-y-2">
          <p className="sr-only">
            {leads && waiting > 0 && `${waiting} waiting to be let in. `}
            {leads && hands > 0 && `${hands} with a raised hand.`}
          </p>
          {isPaused && <p className="sr-only">This call is paused. Nobody can be seen or heard until two vetted adults are watching over it again.</p>}
          {isAway && <Notice>Your connection was lost. Connecting again…</Notice>}
          {isHeld && !isAway && distrust === null && <Notice>Nothing you say or show is being sent while the call changes its keys. This happens when someone was taken out.</Notice>}
          {wasSilenced && !isQuiet && <Notice>The call goes on. Your microphone and camera have been switched off. Switch them on when you are ready.</Notice>}
          {isSoundOnly && <Notice>Only sound is sent and shown, because your connection is poor. Pictures come back when it is better.</Notice>}
          {closed.map((reason) => (
            <Notice key={reason}>{reason}</Notice>
          ))}
          {isOn.screen && isSoundOnly && !isShowing && (
            <Notice>
              <div className="flex flex-wrap items-center gap-3">
                Nobody sees your screen now. They will again when your connection is better.
                {stopSharing}
              </div>
            </Notice>
          )}
        </div>
        {isSoundBlocked && (
          <Notice isUrgent>
            <div className="flex flex-wrap items-center gap-3">
              Your browser is keeping the sound off.
              <Button size="sm" variant="primary" onClick={() => void connection.playSound()}>
                <Volume2 className="size-4" aria-hidden="true" /> Turn on sound
              </Button>
            </div>
          </Notice>
        )}
        {isOn.screen && isShowing && (
          <Notice isUrgent>
            <div className="flex flex-wrap items-center gap-3">
              Everyone in the call sees your screen. Keep records about beneficiaries closed.
              {stopSharing}
            </div>
          </Notice>
        )}
        <ErrorNote message={problem ?? (isAskingToEnd ? null : steps.form.error)} />
      </div>

      {room && <RoomDonorNotice room={room} />}
      <RecordingPanel call={call} />

      <div className={`grid items-start gap-4 ${side ? 'lg:grid-cols-[minmax(0,1fr)_22rem]' : ''}`}>
        {distrust !== null && <UntrustedScreen reason={distrust} />}
        {distrust === null && isPaused && <PauseScreen until={call.paused_until} />}
        {!isQuiet && <Tiles call={call} people={people} streams={streams} />}
        {side && (
          <section id={sideId} aria-label={side === 'people' ? 'People and rules' : 'Messages'} className="flex flex-col rounded-xl border border-line bg-surface">
            {side === 'people' && <PeoplePanel call={call} present={people} />}
            {side === 'chat' && (room ? <RoomChat room={room} /> : <p className="p-4 text-sm text-ink-soft">Loading…</p>)}
          </section>
        )}
      </div>
      {!isQuiet && <Sounds streams={streams} />}

      <div role="toolbar" aria-label="Call controls" className="sticky bottom-0 flex flex-wrap items-center justify-center gap-2 rounded-xl border border-line bg-surface p-3 shadow-lg">
        <Control label="Microphone" isOn={isOn.microphone} disabled={isShut('microphone')} onClick={() => void connection.switch('microphone', !isOn.microphone)}>
          {isOn.microphone ? <Mic aria-hidden="true" /> : <MicOff aria-hidden="true" />}
        </Control>
        <Control label="Camera" isOn={isOn.camera} disabled={isShut('camera')} onClick={() => void connection.switch('camera', !isOn.camera)}>
          {isOn.camera ? <Video aria-hidden="true" /> : <VideoOff aria-hidden="true" />}
        </Control>
        <Control
          label="Share screen"
          isOn={isOn.screen}
          disabled={isShut('screen') || (isSoundOnly && !isOn.screen)}
          onClick={() => (isOn.screen ? void connection.switch('screen', false) : setIsAskingToShare(true))}
        >
          <MonitorUp aria-hidden="true" />
        </Control>
        <Control label="Raise hand" isOn={me?.hand_raised ?? false} disabled={steps.form.busy} onClick={() => steps.raiseHand(!me?.hand_raised)}>
          <Hand aria-hidden="true" />
        </Control>
        <Button size="lg" aria-expanded={side === 'people'} aria-controls={side === 'people' ? sideId : undefined} onClick={() => toggle('people')}>
          <Users aria-hidden="true" /> People{leads && waiting + hands > 0 ? ` (${waiting + hands} new)` : ''}
        </Button>
        <Button size="lg" aria-expanded={side === 'chat'} aria-controls={side === 'chat' ? sideId : undefined} onClick={() => toggle('chat')}>
          <MessageSquare aria-hidden="true" /> Messages
        </Button>
        <Button size="lg" variant="danger" onClick={() => void connection.leave()}>
          <PhoneOff aria-hidden="true" /> Leave
        </Button>
        {leads && (
          <Button size="lg" variant="danger-ghost" onClick={() => setIsAskingToEnd(true)}>
            End for everyone
          </Button>
        )}
      </div>

      <Modal
        open={isAskingToShare}
        onClose={() => setIsAskingToShare(false)}
        title="Before you share your screen"
        size="sm"
        footer={
          <>
            <Button onClick={() => setIsAskingToShare(false)}>Go back</Button>
            <Button
              variant="primary"
              onClick={() => {
                setIsAskingToShare(false)
                void connection.switch('screen', true)
              }}
            >
              Choose what to share
            </Button>
          </>
        }
      >
        <div className="space-y-3 text-sm text-ink">
          <p>Everyone in the call sees what you choose, and they can take pictures of it.</p>
          <p>Close anything with names, health, school or money details of beneficiaries. Share one window rather than your whole screen, so messages that arrive stay private.</p>
        </div>
      </Modal>
      <ConfirmActionDialog
        asking={
          isAskingToEnd
            ? {
                title: 'End the call for everyone?',
                consequence: `Everyone is disconnected at once, and nobody can join this call again.${call.recording?.status === 'running' ? ' The recording stops and is kept.' : ''} To leave only yourself, choose Leave.`,
                confirm: 'End for everyone',
                permanent: true,
              }
            : null
        }
        form={steps.form}
        onConfirm={() =>
          steps.end(() => {
            setIsAskingToEnd(false)
            void connection.look()
          })
        }
        onClose={() => {
          steps.form.clear()
          setIsAskingToEnd(false)
        }}
      />
      {steps.form.modal}
    </div>
  )
}
