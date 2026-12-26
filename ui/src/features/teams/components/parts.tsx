import { ErrorNote, Field, LoadOnUse } from '@/components/records/parts'
import { SearchInput } from '@/components/ui/SearchInput'
import { Select } from '@/components/ui/Select'
import type { Place } from '../api/types'
import type { MemberChoiceList } from '../hooks/useChoices'
import { MAX_SEARCH } from '../model/filters'

export { EditNotice, ErrorNote, Field, LoadFailure, LoadMore, LoadOnUse, SavedNote } from '@/components/records/parts'

/** A search over the whole team, offered only when the list below it is cut short. */
export function MemberSearch({ choices }: Readonly<{ choices: MemberChoiceList }>) {
  if (choices.isError) return <ErrorNote message="The team list could not be loaded. Close this and try again." />
  if (!choices.isPartial && !choices.search) return null
  return <SearchInput label="Find a team member" value={choices.search} placeholder="Find a team member" maxLength={MAX_SEARCH} onChange={choices.setSearch} />
}

interface MemberSelectProps {
  label: string
  choices: MemberChoiceList
  value: string
  /** The name of the person already chosen, who may no longer be offered. */
  chosenName?: string
  exclude?: string
  /** The wording for choosing nobody, when that is allowed. */
  none?: string
  disabled?: boolean
  onChange: (id: string) => void
}

export function MemberSelect({ label, choices, value, chosenName, exclude, none, disabled, onChange }: Readonly<MemberSelectProps>) {
  const offered = choices.members.filter((m) => m.id !== exclude)
  return (
    <LoadOnUse load={choices.load}>
      <Field label={label}>
        <Select value={value} disabled={disabled} onChange={onChange} placeholder={choices.isLoading ? 'Loading the team…' : 'Choose a team member'}>
          {none && <option value="">{none}</option>}
          {value && !offered.some((m) => m.id === value) && <option value={value}>{chosenName ?? 'Chosen member'}</option>}
          {offered.map((m) => (
            <option key={m.id} value={m.id}>
              {m.status === 'On Leave' ? `${m.name} (on leave)` : m.name}
            </option>
          ))}
        </Select>
      </Field>
    </LoadOnUse>
  )
}

interface PlaceSelectProps {
  label: string
  list: { places: Place[]; isPartial: boolean; isLoading: boolean; isError: boolean }
  value: string | null
  chosenName?: string | null
  /** The wording for choosing no place at all, when that is allowed. */
  none?: string
  onChange: (id: string | null) => void
}

export function PlaceSelect({ label, list, value, chosenName, none, onChange }: Readonly<PlaceSelectProps>) {
  return (
    <div className="space-y-1.5">
      <Field label={label}>
        <Select value={value ?? ''} onChange={(id) => onChange(id || null)} placeholder={list.isLoading ? 'Loading…' : 'Choose one'}>
          {none && <option value="">{none}</option>}
          {value && !list.places.some((place) => place.id === value) && <option value={value}>{chosenName ?? 'Chosen earlier'}</option>}
          {list.places.map((place) => (
            <option key={place.id} value={place.id}>
              {place.name}
            </option>
          ))}
        </Select>
      </Field>
      {list.isError && <p className="text-xs text-danger">This list could not be loaded. Close this and try again.</p>}
      {list.isPartial && <p className="text-xs text-ink-soft">Only the places open to your role are listed.</p>}
    </div>
  )
}
