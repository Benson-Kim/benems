import { useState } from 'react'
import { ErrorNote } from '@/components/records/parts'
import { SearchInput } from '@/components/ui/SearchInput'
import type { Person } from '../api/types'
import { usePeople } from '../hooks/queries'
import { CAPACITIES } from '../model/words'

interface Props {
  beneficiaryId: string | null
  onlyCleared: boolean
  /** People who are chosen already. */
  without: readonly string[]
  onPick: (person: Person) => void
}

export function PersonFinder({ beneficiaryId, onlyCleared, without, onPick }: Readonly<Props>) {
  const [text, setText] = useState('')
  const people = usePeople(text, beneficiaryId, onlyCleared)
  const found = (people.data ?? []).filter((person) => !without.includes(person.user_id))
  return (
    <div className="space-y-2">
      <SearchInput label="Find a person" value={text} placeholder="Type a name" maxLength={100} onChange={setText} />
      <p role="status" className="text-xs text-ink-soft">
        {people.isFetching ? 'Searching…' : people.data && found.length === 0 ? 'Nobody found. Only people your access shares a place with are listed.' : ''}
      </p>
      <ErrorNote message={people.isError ? 'People could not be loaded. Try again.' : null} />
      {found.length > 0 && (
        <ul className="max-h-64 divide-y divide-line overflow-y-auto rounded-lg border border-line">
          {found.map((person) => (
            <li key={person.user_id}>
              <button type="button" onClick={() => onPick(person)} className="block w-full px-3 py-2 text-left text-sm text-ink hover:bg-surface-muted">
                <bdi>{person.name}</bdi>
                {person.capacity !== 'member' && <span className="block text-xs text-ink-soft">{CAPACITIES[person.capacity]}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
