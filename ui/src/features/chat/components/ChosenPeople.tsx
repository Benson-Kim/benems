import { X } from 'lucide-react'
import { IconButton } from '@/components/ui/Button'
import { Checkbox } from '@/components/ui/Toggles'
import type { Person } from '../api/types'
import { apart } from '../model/words'

interface Props {
  people: readonly Person[]
  /** Whether two vetted adults have to watch over the conversation. */
  isWatched: boolean
  onSupervisor: (id: string, isSupervisor: boolean) => void
  onLeaveOut: (person: Person) => void
}

/** Whom somebody has picked for a new conversation. */
export function ChosenPeople({ people, isWatched, onSupervisor, onLeaveOut }: Readonly<Props>) {
  return (
    <ul className="space-y-2">
      {people.map((person) => (
        <li key={person.user_id} className="flex items-center justify-between gap-3 rounded-lg border border-line px-3 py-2 text-sm text-ink">
          <span>
            <bdi>{person.name}</bdi>
          </span>
          <span className="flex items-center gap-2">
            {isWatched && (person.capacity === 'member' || person.capacity === 'supervisor') && (
              <Checkbox label="Vetted supervisor" checked={person.capacity === 'supervisor'} onChange={(e) => onSupervisor(person.user_id, e.target.checked)} />
            )}
            <IconButton aria-label={`Leave out ${apart(person.name)}`} onClick={() => onLeaveOut(person)}>
              <X className="size-4" />
            </IconButton>
          </span>
        </li>
      ))}
    </ul>
  )
}
