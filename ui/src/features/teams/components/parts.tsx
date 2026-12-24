import type { ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import { SearchInput } from '@/components/ui/SearchInput'
import { Select } from '@/components/ui/Select'
import { labelClass } from '@/lib/formStyles'
import type { Place } from '../api/types'
import type { MemberChoiceList } from '../hooks/useChoices'
import type { DraftForm } from '../hooks/useDraft'
import { MAX_SEARCH } from '../model/filters'

export function Field({ label, children }: Readonly<{ label: string; children: ReactNode }>) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>{label}</span>
      {children}
    </label>
  )
}

export function ErrorNote({ message }: Readonly<{ message: string | null }>) {
  if (!message) return null
  return (
    <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
      {message}
    </p>
  )
}

export function SavedNote({ message }: Readonly<{ message: string | null }>) {
  if (!message) return null
  return (
    <p role="status" className="rounded-lg bg-success/10 px-3 py-2 text-sm text-success">
      {message}
    </p>
  )
}

interface LoadState {
  hasNextPage: boolean
  isFetchingNextPage: boolean
  fetchNextPage: () => unknown
}

export function LoadMore({ list, what }: Readonly<{ list: LoadState; what: string }>) {
  if (!list.hasNextPage) return null
  return (
    <div className="flex justify-center">
      <Button size="sm" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
        {list.isFetchingNextPage ? 'Loading…' : `Show more ${what}`}
      </Button>
    </div>
  )
}

export function LoadFailure({ message, retry, busy }: Readonly<{ message: string; retry: () => unknown; busy: boolean }>) {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <p role="alert" className="text-sm text-danger">
        {message}
      </p>
      <Button size="sm" disabled={busy} onClick={() => void retry()}>
        {busy ? 'Trying again…' : 'Try again'}
      </Button>
    </div>
  )
}

interface EditNoticeProps {
  edit: DraftForm
  form: { error: string | null; clear: () => void }
}

/** Why the last save was refused, or what somebody else changed in the same record while this form was open. */
export function EditNotice({ edit, form }: Readonly<EditNoticeProps>) {
  if (!edit.overlap) return <ErrorNote message={form.error} />
  const { theirs, both } = edit.overlap
  const settle = (choose: () => unknown) => () => {
    form.clear()
    choose()
  }
  return (
    <div role="alert" className="space-y-2 rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
      <p>Someone else changed this while you had it open: {theirs.join(', ')}. What you typed is still here, but not saved.</p>
      {both.length > 0 && (
        <>
          <p>You both changed these, so keeping yours replaces theirs:</p>
          <ul className="list-disc space-y-1 pl-5">
            {both.map(({ label, now }) => (
              <li key={label} className="wrap-break-word">
                {label}
                {now !== null && <>, now “{now}”</>}
              </li>
            ))}
          </ul>
        </>
      )}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={settle(edit.keepMine)}>
          Keep my changes
        </Button>
        <Button size="sm" onClick={settle(edit.takeTheirs)}>
          Use the latest
        </Button>
      </div>
    </div>
  )
}

/** A search over the whole team, offered only when the list below it is cut short. */
export function MemberSearch({ choices }: Readonly<{ choices: MemberChoiceList }>) {
  if (choices.isError) return <ErrorNote message="The team list could not be loaded. Close this and try again." />
  if (!choices.isPartial && !choices.search) return null
  return <SearchInput label="Find a team member" value={choices.search} placeholder="Find a team member" maxLength={MAX_SEARCH} onChange={choices.setSearch} />
}

/** Reads the choices once somebody reaches for them. Some browsers do not focus a button that is clicked, so a press counts too. */
export function LoadOnUse({ load, className, children }: Readonly<{ load: () => void; className?: string; children: ReactNode }>) {
  return (
    <div className={className} onFocus={load} onPointerDown={load}>
      {children}
    </div>
  )
}

interface MemberSelectProps {
  label: string
  choices: MemberChoiceList
  value: string
  /** The name of the person already chosen, who may no longer be offered. */
  chosenName?: string
  exclude?: string
  onChange: (id: string) => void
}

export function MemberSelect({ label, choices, value, chosenName, exclude, onChange }: Readonly<MemberSelectProps>) {
  const offered = choices.members.filter((m) => m.id !== exclude)
  return (
    <LoadOnUse load={choices.load}>
      <Field label={label}>
        <Select value={value} onChange={onChange} placeholder={choices.isLoading ? 'Loading the team…' : 'Choose a team member'}>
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
