import type { ReactNode } from 'react'
import { ErrorNote, Field } from '@/components/records/parts'
import { DateField } from '@/components/ui/DateField'
import { SearchInput } from '@/components/ui/SearchInput'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { TimeField } from '@/components/ui/TimeField'
import { inputClass } from '@/lib/formStyles'
import { formatCount } from '@/lib/masks'
import { MAX_SEARCH } from '@/lib/records/linkFilters'
import type { SchoolChoiceList } from '../hooks/useSchoolChoices'
import { label as wordsOf, toneFor } from '../model/enums'

export { EditNotice, ErrorNote, Field, LoadFailure, LoadMore, SavedNote } from '@/components/records/parts'

export const CodePill = ({ code }: Readonly<{ code: string }>) => <StatusPill label={wordsOf(code)} tone={toneFor(code)} />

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

interface CountFieldProps {
  label: string
  value: number | null
  disabled?: boolean
  onChange: (value: number | null) => void
}

/** Empty means that nobody has said yet, which is not the same as none. */
export function CountField({ label, value, disabled, onChange }: Readonly<CountFieldProps>) {
  return (
    <Field label={label}>
      <input
        type="text"
        inputMode="numeric"
        autoComplete="off"
        className={`${inputClass} tabular-nums`}
        value={value ?? ''}
        disabled={disabled}
        onChange={(e) => {
          const digits = formatCount(e.target.value)
          onChange(digits === '' ? null : Number(digits))
        }}
      />
    </Field>
  )
}

interface MomentProps {
  label: string
  value: string | null
  disabled?: boolean
  onChange: (value: string | null) => void
}

export function DateInput({ label, value, disabled, onChange }: Readonly<MomentProps>) {
  return (
    <Field label={label}>
      <DateField value={value ?? ''} disabled={disabled} onChange={(iso) => onChange(iso || null)} />
    </Field>
  )
}

export function TimeInput({ label, value, disabled, onChange }: Readonly<MomentProps>) {
  return (
    <Field label={label}>
      <TimeField value={value ?? ''} disabled={disabled} onChange={(time) => onChange(time || null)} />
    </Field>
  )
}

interface CodeSelectProps<T extends string> {
  label: string
  value: T
  options: readonly T[]
  disabled?: boolean
  onChange: (value: T) => void
}

export function CodeSelect<T extends string>({ label, value, options, disabled, onChange }: Readonly<CodeSelectProps<T>>) {
  return (
    <Field label={label}>
      <Select value={value} disabled={disabled} onChange={(next) => onChange(next as T)}>
        {options.map((option) => (
          <option key={option} value={option}>
            {wordsOf(option)}
          </option>
        ))}
      </Select>
    </Field>
  )
}

export function SchoolSelect({ choices, value, onChange }: Readonly<{ choices: SchoolChoiceList; value: string; onChange: (id: string) => void }>) {
  if (choices.isError) return <ErrorNote message="The school list could not be loaded. Close this and try again." />
  return (
    <>
      {(choices.isPartial || choices.search) && (
        <SearchInput label="Find a school" value={choices.search} placeholder="Find a school" maxLength={MAX_SEARCH} onChange={choices.setSearch} />
      )}
      <Field label="School">
        <Select value={value} onChange={onChange} placeholder={choices.isLoading ? 'Loading schools…' : 'Choose a school'}>
          {value && !choices.schools.some((school) => school.id === value) && <option value={value}>Chosen school</option>}
          {choices.schools.map((school) => (
            <option key={school.id} value={school.id}>
              {school.name}
            </option>
          ))}
        </Select>
      </Field>
    </>
  )
}

export function SectionHeading({ title, children }: Readonly<{ title: string; children?: ReactNode }>) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-base font-semibold text-ink">{title}</h2>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </div>
  )
}
