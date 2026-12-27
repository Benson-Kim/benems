import { Select } from '@/components/ui/Select'
import type { Scope } from '../api/types'
import { usePlaces } from '../hooks/queries'
import { Field } from './parts'

const keyOf = ({ type, id }: { type: string; id: string }) => `${type}:${id}`

interface Props {
  value: Scope | null
  /** Offer only places with graduates of their own. */
  toSendTo?: boolean
  disabled?: boolean
  onChange: (scope: Scope) => void
}

/** The record is seen and changed by staff whose access covers this place. */
export function PlaceSelect({ value, toSendTo, disabled, onChange }: Readonly<Props>) {
  const { data: places = [], isError, isSuccess } = usePlaces(toSendTo)
  const chosen = value && keyOf({ type: value.scope_type, id: value.scope_id ?? '' })
  return (
    <div className="space-y-1.5">
      <Field label="Belongs to">
        <Select
          value={chosen ?? ''}
          disabled={disabled}
          placeholder="Choose one"
          onChange={(key) => {
            const place = places.find((one) => keyOf(one) === key)
            if (place) onChange({ scope_type: place.type, scope_id: place.id || null })
          }}
        >
          {places.map((place) => (
            <option key={keyOf(place)} value={keyOf(place)}>
              {place.name}
            </option>
          ))}
        </Select>
      </Field>
      {isError && <p className="text-xs text-danger">This list could not be loaded. Close this and try again.</p>}
      {isSuccess && !places.length && <p className="text-xs text-ink-soft">None of the places you have access to has graduates of its own.</p>}
    </div>
  )
}
