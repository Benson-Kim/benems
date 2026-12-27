import { useState } from 'react'
import { Hand, MicOff } from 'lucide-react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { ErrorNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { Switch } from '@/components/ui/Toggles'
import type { MediaPerson } from '../api/media'
import type { Call, CallPerson } from '../api/types'
import { useCallSteps } from '../hooks/useCalls'
import { identityOf } from '../model/mediaProtocol'
import { isInside, leadsCall, personName, ROLES } from '../model/words'

type Steps = ReturnType<typeof useCallSteps>

function Waiting({ people, steps, canAdmit }: Readonly<{ people: CallPerson[]; steps: Steps; canAdmit: boolean }>) {
  if (people.length === 0) return null
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-semibold text-ink">Waiting ({people.length})</h3>
      <ul className="space-y-2">
        {people.map((person) => (
          <li key={person.id} className="flex items-center justify-between gap-3 text-sm text-ink">
            <span className="wrap-break-word min-w-0">
              {personName(person)}
              {person.state === 'waiting_for_supervisors' && <span className="block text-xs text-ink-soft">Until two vetted adults are there</span>}
            </span>
            {canAdmit && person.state === 'waiting_room' && (
              <Button size="sm" variant="primary" disabled={steps.form.busy} aria-label={`Let in ${personName(person)}`} onClick={() => steps.admit(person.id)}>
                Let in
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

interface RowProps {
  person: CallPerson
  call: Call
  isMuted: boolean
  steps: Steps
  onRemove: () => void
}

function Row({ person, call, isMuted, steps, onRemove }: Readonly<RowProps>) {
  const { me } = call
  const name = personName(person)
  const isMe = person.id === me?.id
  const leads = leadsCall(me)
  // A co-host answers to the host, not the other way round
  const canAct = leads && !isMe && (person.role !== 'host' || me?.role === 'host')
  const isBusy = steps.form.busy
  return (
    <li className="space-y-2 border-t border-line py-3 first:border-t-0">
      <div className="flex items-center justify-between gap-2 text-sm text-ink">
        <span className="wrap-break-word min-w-0">
          {name}
          {isMe && ' (you)'}
          {ROLES[person.role] && <span className="text-ink-soft">, {ROLES[person.role].toLowerCase()}</span>}
          {call.stage_mode && person.is_on_stage && <span className="text-ink-soft">, on stage</span>}
        </span>
        <span className="flex shrink-0 items-center gap-2 text-ink-soft">
          {person.hand_raised && <Hand className="size-4 text-warning" role="img" aria-label="Hand raised" />}
          {(isMuted || person.is_muted_by_host) && <MicOff className="size-4" role="img" aria-label={person.is_muted_by_host ? 'Muted by a host' : 'Microphone off'} />}
        </span>
      </div>
      {canAct && (
        <div role="group" aria-label={`Actions for ${name}`} className="flex flex-wrap gap-2">
          <Button size="sm" disabled={isBusy} onClick={() => steps.changePerson(person.id, { is_muted_by_host: !person.is_muted_by_host })}>
            {person.is_muted_by_host ? 'Allow to speak' : 'Mute'}
          </Button>
          {call.stage_mode && !leadsCall(person) && (
            <Button size="sm" disabled={isBusy} onClick={() => steps.changePerson(person.id, { is_on_stage: !person.is_on_stage })}>
              {person.is_on_stage ? 'Take off stage' : 'Bring on stage'}
            </Button>
          )}
          {me?.role === 'host' && (person.role === 'participant' || person.role === 'co_host') && (
            <Button size="sm" disabled={isBusy} onClick={() => steps.changePerson(person.id, { is_co_host: person.role !== 'co_host' })}>
              {person.role === 'co_host' ? 'Stop as co-host' : 'Make co-host'}
            </Button>
          )}
          <Button size="sm" variant="danger-ghost" disabled={isBusy} onClick={onRemove}>
            Remove
          </Button>
        </div>
      )}
    </li>
  )
}

const RULES = [
  { name: 'is_locked', label: 'Lock the call, so nobody else can join' },
  { name: 'waiting_room_enabled', label: 'Let each person in from the waiting room' },
  { name: 'camera_allowed', label: 'Everyone may use a camera' },
  { name: 'screen_share_allowed', label: 'Everyone may share a screen' },
  { name: 'stage_mode', label: 'Only people on stage can speak' },
] as const

export function PeoplePanel({ call, present }: Readonly<{ call: Call; present: readonly MediaPerson[] }>) {
  const steps = useCallSteps(call)
  const [removing, setRemoving] = useState<CallPerson | null>(null)
  const leads = leadsCall(call.me)
  const waiting = call.people.filter(({ state }) => state === 'waiting_room' || state === 'waiting_for_supervisors')
  // Raised hands first, so whoever leads the call sees them
  const inside = call.people.filter(isInside).sort((a, b) => Number(b.hand_raised) - Number(a.hand_raised))
  const silent = new Set(present.filter((person) => person.isMuted).map((person) => person.identity))

  return (
    <div className="space-y-4 p-4">
      {!removing && <ErrorNote message={steps.form.error} />}
      <Waiting people={waiting} steps={steps} canAdmit={leads} />
      <section className="space-y-1">
        <div className="flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-ink">In the call ({inside.length})</h3>
          {leads && (
            <Button size="sm" disabled={steps.form.busy} onClick={() => steps.muteAll()}>
              Mute everyone except hosts
            </Button>
          )}
        </div>
        <ul>
          {inside.map((person) => (
            <Row key={person.id} person={person} call={call} steps={steps} isMuted={silent.has(identityOf(person))} onRemove={() => setRemoving(person)} />
          ))}
        </ul>
      </section>
      {leads && (
        <section className="space-y-3 border-t border-line pt-4">
          <h3 className="text-sm font-semibold text-ink">Rules of this call</h3>
          {RULES.map(({ name, label }) => (
            <Switch key={name} label={label} checked={call[name]} disabled={steps.form.busy} onChange={(e) => steps.change({ [name]: e.target.checked })} />
          ))}
        </section>
      )}
      <ConfirmActionDialog
        asking={
          removing && {
            title: `Remove ${personName(removing)} from the call?`,
            consequence: 'They are disconnected and cannot join this call again. They stay in the conversation, so they still get its keys. To take those away, take them out of the conversation too.',
            confirm: 'Remove from the call',
            permanent: true,
          }
        }
        form={steps.form}
        onConfirm={() => removing && steps.kick(removing.id, () => setRemoving(null))}
        onClose={() => {
          steps.form.clear()
          setRemoving(null)
        }}
      />
      {steps.form.modal}
    </div>
  )
}
