import { useId } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Select } from '@/components/ui/Select'
import { Checkbox } from '@/components/ui/Toggles'
import {
  isRetreatKind,
  listAllScopes,
  NO_ORGANIZATION_ROLES,
  SCOPE_KIND_LABELS,
  SCOPE_KINDS,
  scopeQueryKey,
  type AccessAdminApi,
  type ScopeChoice,
  type ScopeKind,
} from '@/lib/accessAdmin'
import { UserFacingError } from '@/lib/errors'
import { labelClass } from '@/lib/formStyles'

interface ScopePickerProps {
  value: ScopeChoice
  onChange: (next: ScopeChoice) => void
  /** The role being given: graduates and school representatives never get the whole organization. */
  role: string
  api: Pick<AccessAdminApi, 'listScopes'>
  disabled?: boolean
}

/**
 * Picks where a grant or invitation applies from the server's registry: a registered event,
 * school, graduate, committee or donor partner, or a retreat day or session chosen under its event. Nothing is typed by hand.
 */
export function ScopePicker({ value, onChange, role, api, disabled }: Readonly<ScopePickerProps>) {
  const kindId = useId()
  const eventId = useId()
  const scopeId = useId()
  const retreat = isRetreatKind(value.kind)
  const kinds = SCOPE_KINDS.filter((k) => k !== 'ORGANIZATION' || !NO_ORGANIZATION_ROLES.includes(role))

  const events = useQuery({
    queryKey: scopeQueryKey('EVENT'),
    queryFn: () => listAllScopes(api, { kind: 'EVENT' }),
    enabled: value.kind === 'EVENT' || retreat,
  })
  // A retreat's event is kept as the parent of the chosen retreat, or of nothing yet while the event alone is picked
  const parentId = retreat ? (value.parentId ?? null) : null
  const options = useQuery({
    queryKey: scopeQueryKey(value.kind, parentId),
    queryFn: () => listAllScopes(api, { kind: value.kind, parentId }),
    enabled: retreat ? parentId !== null : value.kind !== 'ORGANIZATION' && value.kind !== 'EVENT',
  })

  const setKind = (kind: string) => onChange({ kind: kind as ScopeKind, scopeId: null, parentId: null, includeDescendants: false })
  const list = value.kind === 'EVENT' ? events : options
  const failed = list.isError ? (list.error instanceof UserFacingError ? list.error.message : 'The list could not be loaded.') : null
  const scopes = list.data?.scopes ?? []
  const kindLabel = SCOPE_KIND_LABELS[value.kind].toLowerCase()

  return (
    <div className="space-y-3">
      <div className="space-y-1">
        <label htmlFor={kindId} className={labelClass}>
          Applies to
        </label>
        <Select id={kindId} value={value.kind} onChange={setKind} disabled={disabled}>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {SCOPE_KIND_LABELS[k]}
            </option>
          ))}
        </Select>
      </div>

      {retreat && (
        <div className="space-y-1">
          <label htmlFor={eventId} className={labelClass}>
            Event the retreat belongs to
          </label>
          <Select
            id={eventId}
            value={parentId ?? ''}
            placeholder={events.isPending ? 'Loading events…' : 'Choose an event'}
            onChange={(next) => onChange({ ...value, parentId: next || null, scopeId: null })}
            disabled={disabled || events.isPending}
          >
            {(events.data?.scopes ?? []).map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
        </div>
      )}

      {value.kind !== 'ORGANIZATION' && (!retreat || parentId) && (
        <div className="space-y-1">
          <label htmlFor={scopeId} className={labelClass}>
            {SCOPE_KIND_LABELS[value.kind]}
          </label>
          <Select
            id={scopeId}
            value={value.scopeId ?? ''}
            placeholder={list.isPending ? 'Loading…' : scopes.length === 0 ? `No ${kindLabel} is registered yet` : `Choose ${/^[aeiou]/.test(kindLabel) ? 'an' : 'a'} ${kindLabel}`}
            onChange={(next) => onChange({ ...value, scopeId: next || null })}
            disabled={disabled || list.isPending || scopes.length === 0}
          >
            {scopes.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
          {failed && (
            <p role="alert" className="text-xs text-danger">
              {failed}
            </p>
          )}
          {list.data?.truncated && <p className="text-xs text-ink-soft">Only the first {scopes.length} are listed.</p>}
          {!list.isPending && !failed && scopes.length === 0 && <p className="text-xs text-ink-soft">Register it on the Scopes tab first.</p>}
        </div>
      )}

      {value.kind === 'EVENT' && (
        <Checkbox
          label="Include the event's retreat days and sessions"
          checked={value.includeDescendants}
          disabled={disabled}
          onChange={(e) => onChange({ ...value, includeDescendants: e.target.checked })}
        />
      )}
    </div>
  )
}
