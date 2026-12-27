import { useEffect, useRef, useState } from 'react'
import { CalendarClock, Phone, ShieldAlert, VideoOff } from 'lucide-react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { ErrorNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { Checkbox, Switch } from '@/components/ui/Toggles'
import { formatDateTime } from '@/lib/dates'
import type { Call } from '../api/types'
import { useCallSteps } from '../hooks/useCalls'
import { useCameraPreview } from '../hooks/useScreen'
import { CONSENT_POINTS } from '../model/consent'
import { isEncrypted, MEETING_KINDS } from '../model/words'
import { Notice, Panel, Protection } from './parts'

function Preview({ isOn }: Readonly<{ isOn: boolean }>) {
  const { stream, problem } = useCameraPreview(isOn)
  const element = useRef<HTMLVideoElement>(null)
  useEffect(() => {
    if (element.current) element.current.srcObject = stream
  }, [stream])
  return (
    <div className="space-y-2">
      <div className="flex aspect-video items-center justify-center overflow-hidden rounded-lg bg-brand-navy text-white">
        {stream ? (
          <video ref={element} aria-label="Your camera, seen only by you" autoPlay playsInline muted className="size-full -scale-x-100 object-cover" />
        ) : (
          <p className="flex items-center gap-2 text-sm">
            <VideoOff className="size-4" aria-hidden="true" /> {isOn && !problem ? 'Opening your camera…' : 'Your camera is off'}
          </p>
        )}
      </div>
      <ErrorNote message={problem} />
    </div>
  )
}

/** A call for later. Whoever planned it starts it or calls it off. */
export function Planned({ call, ownId }: Readonly<{ call: Call; ownId: string }>) {
  const { form, startPlanned, end } = useCallSteps(call)
  const [isAsking, setIsAsking] = useState(false)
  return (
    <Panel icon={CalendarClock} title={`Planned for ${formatDateTime(call.scheduled_for ?? '')}`}>
      <Protection isEncrypted={isEncrypted(call)} />
      {call.created_by === ownId ? (
        <>
          <p className="text-sm text-ink-soft">People in the conversation can join once you start it.</p>
          {!isAsking && <ErrorNote message={form.error} />}
          <div className="flex flex-wrap gap-3">
            <Button variant="primary" disabled={form.busy} onClick={startPlanned}>
              {form.busy ? 'Starting…' : 'Start the call'}
            </Button>
            <Button variant="danger-ghost" disabled={form.busy} onClick={() => setIsAsking(true)}>
              Cancel this call
            </Button>
          </div>
          <ConfirmActionDialog
            asking={isAsking ? { title: 'Cancel this call?', consequence: 'Nobody can join it any more. To meet after all, plan a new call.', confirm: 'Cancel the call', permanent: true } : null}
            form={form}
            onConfirm={() => end(() => setIsAsking(false))}
            onClose={() => {
              form.clear()
              setIsAsking(false)
            }}
          />
          {form.modal}
        </>
      ) : (
        <p role="status" className="text-sm text-ink-soft">
          This page lets you join as soon as whoever planned the call has started it.
        </p>
      )}
    </Panel>
  )
}

interface PreJoinProps {
  call: Call
  canJoin: boolean
  isJoining: boolean
  onJoin: (wanted: { microphone: boolean; camera: boolean }, hasAgreed: boolean) => void
}

export function PreJoin({ call, canJoin, isJoining, onJoin }: Readonly<PreJoinProps>) {
  const [microphone, setMicrophone] = useState(true)
  const [camera, setCamera] = useState(false)
  const [agrees, setAgrees] = useState(false)
  const encrypted = isEncrypted(call)
  const mustAgree = !encrypted && call.recording?.own_answer !== 'GRANTED'

  if (!canJoin) {
    return (
      <Panel icon={ShieldAlert} title="This browser cannot join encrypted calls">
        <p className="text-sm text-ink-soft">It has no way to encrypt sound and pictures before they leave your device. Use an up-to-date Chrome, Edge, Firefox or Safari.</p>
      </Panel>
    )
  }
  return (
    <Panel icon={Phone} title={isJoining ? 'Joining…' : 'Ready to join?'}>
      <p className="text-sm text-ink-soft">{MEETING_KINDS[call.kind]}</p>
      <Protection isEncrypted={encrypted} />
      {/* The camera is let go before the call opens it, because some computers let only one use it */}
      <Preview isOn={camera && !isJoining} />
      <div className="flex flex-wrap gap-x-6 gap-y-3">
        <Switch label="Microphone" checked={microphone} disabled={isJoining} onChange={(e) => setMicrophone(e.target.checked)} />
        <Switch label="Camera" checked={camera} disabled={isJoining} onChange={(e) => setCamera(e.target.checked)} />
      </div>
      {call.kind === 'safeguarded_minor' && <Notice>Two vetted adults watch over this call. It pauses when fewer than two are there.</Notice>}
      {!encrypted && (
        <div className="space-y-3 rounded-lg border border-warning/40 bg-warning/10 p-4 text-sm text-ink">
          <h3 className="font-semibold">Before you join</h3>
          <ul className="list-disc space-y-1 pl-5">
            {CONSENT_POINTS.map((point) => (
              <li key={point}>{point}</li>
            ))}
          </ul>
          {mustAgree && <Checkbox label="I agree to be recorded." checked={agrees} disabled={isJoining} onChange={(e) => setAgrees(e.target.checked)} />}
        </div>
      )}
      <Button variant="primary" disabled={isJoining || (mustAgree && !agrees)} onClick={() => onJoin({ microphone, camera }, mustAgree)}>
        {isJoining ? 'Joining…' : mustAgree ? 'Agree and join' : 'Join the call'}
      </Button>
    </Panel>
  )
}
