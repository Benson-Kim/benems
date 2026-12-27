import { useState } from 'react'
import { ShieldCheck } from 'lucide-react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { ErrorNote, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { Checkbox } from '@/components/ui/Toggles'
import type { Participant, Person, Room } from '../api/types'
import { usePeopleKeys } from '../hooks/queries'
import { useRoomSteps } from '../hooks/useRoomSteps'
import type { PersonKeys } from '../model/workerProtocol'
import { apart, CAPACITIES } from '../model/words'
import { PersonFinder } from './PersonFinder'

const MAX_TITLE = 150

function keyWords(keys: PersonKeys | undefined): string {
  if (!keys || keys.standing === 'none') return 'Uses conversations on no device'
  if (keys.standing === 'changed') return 'Has a new device you have not accepted'
  return keys.verified ? 'You compared numbers' : 'Numbers not compared'
}

function PersonRow({ person, keys, isSelf, canRemove, onCompare, onRemove }: Readonly<{
  person: Participant
  keys: PersonKeys | undefined
  isSelf: boolean
  canRemove: boolean
  onCompare: () => void
  onRemove: () => void
}>) {
  const roles = [person.is_manager ? 'Manages this conversation' : '', person.capacity === 'member' ? '' : CAPACITIES[person.capacity]].filter(Boolean)
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 py-3">
      <div className="text-sm text-ink">
        <p className="flex items-center gap-1.5 font-medium">
          <bdi>{person.name || 'Someone'}</bdi>
          {isSelf && ' (you)'}
          {keys?.verified && <ShieldCheck className="size-4 text-success" aria-hidden="true" />}
        </p>
        {roles.length > 0 && <p className="text-xs text-ink-soft">{roles.join(', ')}</p>}
        {!isSelf && <p className="text-xs text-ink-soft">{keyWords(keys)}</p>}
      </div>
      {!isSelf && (
        <div className="flex gap-2">
          {keys && keys.standing !== 'none' && (
            <Button size="sm" onClick={onCompare}>
              Compare numbers
            </Button>
          )}
          {canRemove && (
            <Button size="sm" variant="danger-ghost" onClick={onRemove}>
              Remove
            </Button>
          )}
        </div>
      )}
    </li>
  )
}

interface Props {
  room: Room
  ownId: string
  /** Opens with the question whether to leave. */
  isLeaving: boolean
  onCompare: (person: { id: string; name: string }) => void
  onLeft: () => void
  onClose: () => void
}

export function PeopleDrawer({ room, ownId, isLeaving, onCompare, onLeft, onClose }: Readonly<Props>) {
  const { form, rename, add, remove } = useRoomSteps(room)
  const keys = usePeopleKeys(room.people.map((person) => person.user_id))
  const [title, setTitle] = useState(room.title)
  const [isAdding, setIsAdding] = useState(false)
  const [asSupervisor, setAsSupervisor] = useState(false)
  const self = room.people.find((person) => person.user_id === ownId) ?? null
  const [leaving, setLeaving] = useState<Participant | null>(isLeaving ? self : null)
  const isGroup = room.kind !== 'direct'
  const isLeavingSelf = leaving?.user_id === ownId

  const pick = ({ user_id, capacity }: Person) =>
    add(user_id, asSupervisor && capacity === 'member' ? 'supervisor' : capacity, () => {
      setIsAdding(false)
      setAsSupervisor(false)
    })
  const confirmLeaving = () => {
    if (!leaving) return
    remove(leaving.user_id, () => {
      setLeaving(null)
      if (isLeavingSelf) onLeft()
    })
  }

  return (
    <SidePanel open onClose={onClose} title="People" footer={<Button onClick={onClose}>Close</Button>}>
      <div className="space-y-5">
        {!leaving && <ErrorNote message={form.error} />}
        {isGroup && room.is_manager && (
          <div className="flex items-end gap-2">
            <div className="grow">
              <TextField label="Title" value={title} maxLength={MAX_TITLE} disabled={form.busy} onChange={setTitle} />
            </div>
            <Button disabled={form.busy || title.trim() === room.title} onClick={() => rename(title.trim(), () => undefined)}>
              Save
            </Button>
          </div>
        )}
        <ul className="divide-y divide-line">
          {room.people.map((person) => (
            <PersonRow
              key={person.user_id}
              person={person}
              keys={keys.data?.find((one) => one.user_id === person.user_id)}
              isSelf={person.user_id === ownId}
              canRemove={room.is_manager && isGroup}
              onCompare={() => onCompare({ id: person.user_id, name: person.name || 'this person' })}
              onRemove={() => setLeaving(person)}
            />
          ))}
        </ul>
        {isGroup && room.is_manager && !isAdding && <Button onClick={() => setIsAdding(true)}>Add someone</Button>}
        {isAdding && room.kind === 'safeguarded_beneficiary' && (
          <Checkbox label="Add them as a vetted supervisor" checked={asSupervisor} disabled={form.busy} onChange={(e) => setAsSupervisor(e.target.checked)} />
        )}
        {isAdding && (
          <PersonFinder
            beneficiaryId={room.beneficiary_id}
            onlyCleared={room.is_safeguarding}
            without={room.people.map((person) => person.user_id)}
            onPick={pick}
          />
        )}
        {isAdding && <p className="text-xs text-ink-soft">Someone you add reads what is written from then on, and nothing from before.</p>}
        <Button variant="danger-ghost" onClick={() => setLeaving(self)}>
          Leave this conversation
        </Button>
      </div>
      <ConfirmActionDialog
        asking={
          leaving && {
            title: isLeavingSelf ? 'Leave this conversation?' : `Remove ${apart(leaving.name)}?`,
            consequence: isLeavingSelf
              ? isGroup
                ? 'You get no new messages from it. Someone who manages it would have to add you again.'
                : 'You get no new messages from it, and nobody can add you again. You can start a new one.'
              : 'They get no new messages. What they have already read stays on their devices.',
            confirm: isLeavingSelf ? 'Leave' : 'Remove',
            permanent: true,
          }
        }
        form={form}
        onConfirm={confirmLeaving}
        onClose={() => {
          form.clear()
          setLeaving(null)
        }}
      />
      {form.modal}
    </SidePanel>
  )
}
