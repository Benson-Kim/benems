import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { Field } from '@/components/records/parts'
import { inputClass } from '@/lib/formStyles'

export { ErrorNote, Field, LoadFailure, LoadMore, SavedNote } from '@/components/records/parts'

export function BackLink({ to, children }: Readonly<{ to: string; children: ReactNode }>) {
  return (
    <Link to={to} className="inline-flex items-center gap-1.5 text-sm font-medium text-action">
      <ArrowLeft className="size-4" aria-hidden="true" /> {children}
    </Link>
  )
}

interface TextFieldProps {
  label: string
  value: string
  maxLength: number
  placeholder?: string
  disabled?: boolean
  onChange: (value: string) => void
}

export function TextField({ label, onChange, ...input }: Readonly<TextFieldProps>) {
  return (
    <Field label={label}>
      <input type="text" autoComplete="off" className={inputClass} {...input} onChange={(e) => onChange(e.target.value)} />
    </Field>
  )
}

interface WholeNumberFieldProps {
  label: string
  value: number
  disabled?: boolean
  onChange: (value: number) => void
}

const MOST_DIGITS = 5

export function WholeNumberField({ label, value, disabled, onChange }: Readonly<WholeNumberFieldProps>) {
  return (
    <Field label={label}>
      <input
        type="text"
        inputMode="numeric"
        autoComplete="off"
        className={`${inputClass} tabular-nums`}
        value={value || ''}
        disabled={disabled}
        onChange={(e) => onChange(Number(e.target.value.replace(/\D/g, '').slice(0, MOST_DIGITS)))}
      />
    </Field>
  )
}

/** A grey box around one part of a form or page. */
export function Panel({ title, actions, children }: Readonly<{ title: string; actions?: ReactNode; children: ReactNode }>) {
  return (
    <section className="space-y-4 rounded-xl border border-line bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-ink">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  )
}
