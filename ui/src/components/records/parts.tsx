import type { ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { DraftForm } from './useDraft'

export function Field({ label, hint, children }: Readonly<{ label: string; hint?: string; children: ReactNode }>) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>{label}</span>
      {children}
      {hint && <span className="block text-xs text-ink-soft">{hint}</span>}
    </label>
  )
}

interface TextFieldProps {
  label: string
  hint?: string
  value: string
  maxLength: number
  placeholder?: string
  disabled?: boolean
  onChange: (value: string) => void
}

export function TextField({ label, hint, onChange, ...input }: Readonly<TextFieldProps>) {
  return (
    <Field label={label} hint={hint}>
      <input type="text" autoComplete="off" className={inputClass} {...input} onChange={(e) => onChange(e.target.value)} />
    </Field>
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

/** Reads the choices once somebody reaches for them. Some browsers do not focus a button that is clicked, so a press counts too. */
export function LoadOnUse({ load, className, children }: Readonly<{ load: () => void; className?: string; children: ReactNode }>) {
  return (
    <div className={className} onFocus={load} onPointerDown={load}>
      {children}
    </div>
  )
}
