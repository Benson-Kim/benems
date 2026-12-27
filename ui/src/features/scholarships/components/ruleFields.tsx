import type { ReactNode } from 'react'
import { Select } from '@/components/ui/Select'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { Blank, FactSpec, FactValue } from '../model/rubricTypes'
import { factName, valueName } from '../model/rubricWords'

export function Labelled({ label, children }: Readonly<{ label: string; children: ReactNode }>) {
  return (
    <label className="block min-w-0 space-y-1.5">
      <span className={labelClass}>{label}</span>
      {children}
    </label>
  )
}

interface WholeNumberProps {
  label: string
  value: Blank<number>
  min: number
  max: number
  onChange: (value: Blank<number>) => void
}

/** Empty or half-typed text is null, which the rules refuse, rather than a number nobody meant. */
export function WholeNumber({ label, value, min, max, onChange }: Readonly<WholeNumberProps>) {
  return (
    <Labelled label={label}>
      <input
        type="number"
        inputMode="numeric"
        step={1}
        min={min}
        max={max}
        className={inputClass}
        value={value ?? ''}
        onChange={(e) => onChange(/^-?\d+$/.test(e.target.value) ? Number(e.target.value) : null)}
      />
    </Labelled>
  )
}

interface FactSelectProps {
  label: string
  value: string
  facts: readonly FactSpec[]
  onChange: (spec: FactSpec) => void
}

export function FactSelect({ label, value, facts, onChange }: Readonly<FactSelectProps>) {
  const choose = (key: string) => {
    const spec = facts.find((one) => one.key === key)
    if (spec) onChange(spec)
  }
  return (
    <Labelled label={label}>
      <Select value={value} onChange={choose}>
        {facts.map((spec) => (
          <option key={spec.key} value={spec.key}>
            {factName(spec)}
          </option>
        ))}
      </Select>
    </Labelled>
  )
}

interface FactValueFieldProps {
  label: string
  spec: FactSpec
  value: Blank<FactValue>
  onChange: (value: Blank<FactValue>) => void
  /** Offers "Not known" as well. */
  mayBeUnknown?: boolean
}

export function FactValueField({ label, spec, value, onChange, mayBeUnknown = false }: Readonly<FactValueFieldProps>) {
  if (spec.type === 'integer') {
    return <WholeNumber label={label} value={typeof value === 'number' ? value : null} min={spec.minimum} max={spec.maximum} onChange={onChange} />
  }
  const choices: FactValue[] = spec.type === 'boolean' ? [true, false] : spec.allowed
  return (
    <Labelled label={label}>
      <Select value={value === null ? '' : String(value)} onChange={(text) => onChange(choices.find((choice) => String(choice) === text) ?? null)}>
        {mayBeUnknown ? <option value="">Not known</option> : null}
        {choices.map((choice) => (
          <option key={String(choice)} value={String(choice)}>
            {valueName(spec, choice)}
          </option>
        ))}
      </Select>
    </Labelled>
  )
}
