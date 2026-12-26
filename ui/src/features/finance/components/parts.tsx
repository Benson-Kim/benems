import type { ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { SidePanel } from '@/components/ui/SidePanel'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { labelClass } from '@/lib/formStyles'
import { formatMoney, type Currency } from '@/lib/money'
import type { FieldDisplay, FieldLabels } from '@/lib/staleSave'
import type { BudgetLine } from '../api/types'
import type { useStartedFrom } from '../hooks/useStartedFrom'
import type { FormWrite } from '../hooks/useWrite'
import { NO_LINE } from '../model/drafts'
import type { FailureWords } from '../model/errors'

export function Field({ label, hint, children }: Readonly<{ label: string; hint?: string; children: ReactNode }>) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>{label}</span>
      {children}
      {hint && <span className="block text-xs text-ink-soft">{hint}</span>}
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

export function QuietNote({ children }: Readonly<{ children: ReactNode }>) {
  return <p className="text-sm text-ink-soft">{children}</p>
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

interface MoreRows {
  hasNextPage: boolean
  isFetchingNextPage: boolean
  fetchNextPage: () => unknown
}

export function LoadMore({ list, what }: Readonly<{ list: MoreRows; what: string }>) {
  if (!list.hasNextPage) return null
  return (
    <div className="flex justify-center">
      <Button size="sm" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
        {list.isFetchingNextPage ? 'Loading…' : `Show more ${what}`}
      </Button>
    </div>
  )
}

export function Money({ minor, currency }: Readonly<{ minor: number; currency: Currency }>) {
  return <span className="whitespace-nowrap tabular-nums">{formatMoney(minor, currency)}</span>
}

export function Remaining({ minor, currency }: Readonly<{ minor: number; currency: Currency }>) {
  if (minor >= 0) return <Money minor={minor} currency={currency} />
  return <span className="font-medium whitespace-nowrap text-danger tabular-nums">Over by {formatMoney(-minor, currency)}</span>
}

export function LineSelect({ value, lines, nameOf, onChange }: Readonly<{ value: string; lines: readonly BudgetLine[]; nameOf: (id: string) => string; onChange: (id: string) => void }>) {
  return (
    <Select value={value} onChange={onChange}>
      <option value="">{NO_LINE}</option>
      {value && !lines.some((l) => l.id === value) && <option value={value}>{nameOf(value)}</option>}
      {lines.map((l) => (
        <option key={l.id} value={l.id}>
          {nameOf(l.id)}
        </option>
      ))}
    </Select>
  )
}

interface FormPanelProps {
  id: string
  title: string
  subtitle?: string
  submitLabel: string
  form: FormWrite
  blocked: boolean
  onClose: () => void
  children: ReactNode
}

export function FormPanel({ id, title, subtitle, submitLabel, form, blocked, onClose, children }: Readonly<FormPanelProps>) {
  const close = () => {
    if (!form.busy) onClose()
  }
  return (
    <SidePanel
      open
      onClose={close}
      title={title}
      subtitle={subtitle}
      footer={
        <>
          <Button type="button" disabled={form.busy} onClick={close}>
            Cancel
          </Button>
          <Button type="submit" form={id} variant="primary" disabled={form.busy || blocked}>
            {form.busy ? 'Saving…' : submitLabel}
          </Button>
        </>
      }
    >
      {children}
      {form.modal}
    </SidePanel>
  )
}

interface Editable {
  id: string
  version: number
  archived_at: string | null
  archive_reason: string
}

interface EditNoticeProps<R extends Editable, V> {
  started: ReturnType<typeof useStartedFrom<R>>
  form: FormWrite
  mine: V
  valuesOf: (row: R) => V
  labels: FieldLabels<V>
  display?: FieldDisplay<V>
  words: FailureWords
  onTakeTheirs: (values: V) => void
  /** Saves what was typed against the newer row. */
  onKeepMine: (newer: R) => void
  onClose: () => void
}

/** Why the last save was refused, or what somebody else saved on the same row while the form was open. */
export function EditNotice<R extends Editable, V>(props: Readonly<EditNoticeProps<R, V>>) {
  const { started, form, mine, valuesOf, labels, display, words, onTakeTheirs, onKeepMine, onClose } = props
  const { newer, isGone, follow } = started
  if (isGone) return <ErrorNote message={words.closed} />
  if (!newer || form.busy) return <ErrorNote message={form.error} />
  return (
    <StaleSaveNotice
      mine={mine}
      current={{ id: newer.id, version: newer.version, archivedAt: newer.archived_at, archiveReason: newer.archive_reason }}
      valuesOf={() => valuesOf(newer)}
      labels={labels}
      display={display}
      busy={form.busy}
      onLoadLatest={() => {
        form.clear()
        follow()
        onTakeTheirs(valuesOf(newer))
      }}
      onOverwrite={() => {
        form.clear()
        follow()
        onKeepMine(newer)
      }}
      onClose={onClose}
    />
  )
}
