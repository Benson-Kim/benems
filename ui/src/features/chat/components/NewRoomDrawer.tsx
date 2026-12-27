import { useState } from 'react'
import { X } from 'lucide-react'
import { BeneficiaryFinder } from '@/components/beneficiary/BeneficiaryFinder'
import { FormDrawer } from '@/components/records/FormDrawer'
import { TextField } from '@/components/records/parts'
import { Button, IconButton } from '@/components/ui/Button'
import { Checkbox, RadioGroup } from '@/components/ui/Toggles'
import { can } from '@/lib/permissions'
import { useSignedInUser, type SignedInUserSnapshot } from '@/lib/session'
import type { Person, RoomKind } from '../api/types'
import { useOpenRoom } from '../hooks/useRoomSteps'
import { ROOM_KINDS } from '../model/words'
import { PersonFinder } from './PersonFinder'

const MAX_TITLE = 150

function kindsFor(user: SignedInUserSnapshot): RoomKind[] {
  const place = user.grants.find((grant) => grant.id === user.activeGrantId)?.scopeType
  const kinds: RoomKind[] = ['direct']
  if (place === 'COMMITTEE') kinds.push('committee')
  if (place === 'DONOR_PARTNER') kinds.push('stakeholder')
  if (can(user, 'beneficiary.contact')) kinds.push('graduate_support')
  if (user.hasSafeguardingGrant) kinds.push('safeguarded_beneficiary')
  return kinds
}

interface Props {
  onOpened: (roomId: string) => void
  onClose: () => void
}

export function NewRoomDrawer({ onOpened, onClose }: Readonly<Props>) {
  const user = useSignedInUser()
  const kinds = kindsFor(user)
  const { form, open } = useOpenRoom()
  const [kind, setKind] = useState<RoomKind>(kinds[0])
  const [title, setTitle] = useState('')
  const [about, setAbout] = useState<{ id: string; name: string } | null>(null)
  const [people, setPeople] = useState<Person[]>([])
  const [watchesOver, setWatchesOver] = useState(false)
  const needsBeneficiary = kind === 'graduate_support' || kind === 'safeguarded_beneficiary'
  const isWatched = kind === 'safeguarded_beneficiary'
  const isFull = kind === 'direct' && people.length > 0

  const start = (next: RoomKind) => {
    setKind(next)
    setAbout(null)
    setPeople([])
    setWatchesOver(false)
    form.clear()
  }
  const submit = () => {
    if (needsBeneficiary && !about) return form.refuse('Choose who the conversation is about.')
    if (people.length === 0) return form.refuse('Choose who to talk to.')
    open(
      {
        kind,
        title: title.trim(),
        people: people.map(({ user_id, capacity }) => ({ user_id, capacity })),
        own_capacity: isWatched && watchesOver ? 'supervisor' : 'member',
        scope_id: null,
        beneficiary_id: about?.id ?? null,
      },
      onOpened,
    )
  }
  const setSupervisor = (id: string, isSupervisor: boolean) =>
    setPeople((now) => now.map((person) => (person.user_id === id ? { ...person, capacity: isSupervisor ? 'supervisor' : 'member' } : person)))

  return (
    <FormDrawer title="New conversation" submitLabel="Start" form={form} onSubmit={submit} onClose={onClose}>
      {kinds.length > 1 && <RadioGroup name="room-kind" legend="Kind" options={kinds} optionLabel={(one) => ROOM_KINDS[one]} value={kind} onChange={start} />}
      {needsBeneficiary &&
        (about ? (
          <div className="flex items-center justify-between gap-3 text-sm text-ink">
            <span>
              About <bdi>{about.name}</bdi>
            </span>
            <Button size="sm" onClick={() => start(kind)}>
              Change
            </Button>
          </div>
        ) : (
          <BeneficiaryFinder label="Who is it about?" stage={kind === 'graduate_support' ? 'Graduate' : undefined} onPick={setAbout} />
        ))}
      {people.length > 0 && (
        <ul className="space-y-2">
          {people.map((person) => (
            <li key={person.user_id} className="flex items-center justify-between gap-3 rounded-lg border border-line px-3 py-2 text-sm text-ink">
              <span>
                <bdi>{person.name}</bdi>
              </span>
              <span className="flex items-center gap-2">
                {isWatched && (person.capacity === 'member' || person.capacity === 'supervisor') && (
                  <Checkbox label="Vetted supervisor" checked={person.capacity === 'supervisor'} onChange={(e) => setSupervisor(person.user_id, e.target.checked)} />
                )}
                <IconButton aria-label={`Leave out ${apart(person.name)}`} onClick={() => setPeople((now) => now.filter((one) => one !== person))}>
                  <X className="size-4" />
                </IconButton>
              </span>
            </li>
          ))}
        </ul>
      )}
      {!isFull && (!needsBeneficiary || about) && (
        <PersonFinder
          key={kind}
          beneficiaryId={about?.id ?? null}
          onlyCleared={isWatched}
          without={people.map((person) => person.user_id)}
          onPick={(person) => setPeople((now) => [...now, person])}
        />
      )}
      {isWatched && <Checkbox label="I am here as a vetted supervisor" checked={watchesOver} onChange={(e) => setWatchesOver(e.target.checked)} />}
      {kind !== 'direct' && <TextField label="Title (optional)" value={title} maxLength={MAX_TITLE} onChange={setTitle} />}
      {kind !== 'direct' && <p className="text-xs text-ink-soft">The server can read the title, but not the messages.</p>}
    </FormDrawer>
  )
}
