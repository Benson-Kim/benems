import { useId, type ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { TextArea } from '@/components/ui/TextArea'
import { labelClass } from '@/lib/formStyles'
import type { FormWrite } from '../hooks/useWrite'
import type { Confirmation } from '../model/viewModels'

export function Section({ title, aside, children }: Readonly<{ title: string; aside?: ReactNode; children: ReactNode }>) {
  const headingId = useId()
  return (
    <section aria-labelledby={headingId} className="space-y-3 rounded-lg border border-line p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={headingId} className="text-sm font-semibold text-ink">
          {title}
        </h3>
        {aside}
      </div>
      {children}
    </section>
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

/** Why a person cannot do something they might expect to do here. */
export function RefusalNote({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <p role="note" className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
      {children}
    </p>
  )
}

interface TextFieldProps {
  label: string
  hint?: string
  value: string
  onChange: (value: string) => void
  maxLength: number
  rows?: number
  disabled?: boolean
}

export function TextField({ label, hint, value, onChange, maxLength, rows = 3, disabled }: Readonly<TextFieldProps>) {
  const id = useId()
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className={labelClass}>
        {label}
      </label>
      <TextArea
        id={id}
        rows={rows}
        maxLength={maxLength}
        value={value}
        disabled={disabled}
        aria-describedby={hint ? `${id}-hint` : undefined}
        onChange={(e) => onChange(e.target.value)}
      />
      {hint && (
        <p id={`${id}-hint`} className="text-xs text-ink-soft">
          {hint}
        </p>
      )}
    </div>
  )
}

interface ConfirmDialogProps {
  /** Null keeps the dialog closed. */
  asking: Confirmation | null
  form: Pick<FormWrite, 'busy' | 'error' | 'isOutdated'>
  onConfirm: () => void
  onClose: () => void
}

/** States what will happen before it does. */
export function ConfirmDialog({ asking, form, onConfirm, onClose }: Readonly<ConfirmDialogProps>) {
  return (
    <Modal
      open={asking !== null}
      onClose={() => !form.busy && onClose()}
      title={asking?.title ?? ''}
      size="sm"
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            {form.isOutdated ? 'Close' : 'Go back'}
          </Button>
          <Button variant={asking?.permanent ? 'danger' : 'primary'} disabled={form.busy || form.isOutdated} onClick={onConfirm}>
            {form.busy ? 'Saving…' : asking?.confirm}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-ink">{asking?.consequence}</p>
        <ErrorNote message={form.error} />
      </div>
    </Modal>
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
