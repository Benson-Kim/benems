import { useId, type ComponentPropsWithRef, type ReactNode } from 'react'
import { labelClass } from '@/lib/formStyles'

// Switch, checkbox and radio group. Each keeps a real, visually hidden <input>, so forms,
// keyboard use and screen readers work as native; the drawn parts and their motion live in
// index.css (.switch-*, .cb-*, .radio-*).

type ToggleProps = Omit<ComponentPropsWithRef<'input'>, 'type' | 'size'> & {
  label: ReactNode
}

/** An on/off setting that takes effect as a state, such as "On leave". */
export function Switch({ label, className = '', ...input }: Readonly<ToggleProps>) {
  return (
    <label className={`switch-label ${className}`}>
      <input type="checkbox" role="switch" className="switch-input" {...input} />
      <span className="switch-track" aria-hidden="true">
        <span className="switch-thumb" />
      </span>
      {label}
    </label>
  )
}

/** A tick for choosing items or agreeing to something, such as a role. */
export function Checkbox({ label, className = '', ...input }: Readonly<ToggleProps>) {
  return (
    <label className={`cb-label ${className}`}>
      <input type="checkbox" className="cb-input" {...input} />
      <span className="cb-box" aria-hidden="true">
        <svg className="cb-check" viewBox="0 0 14 14">
          <path d="M2.5 7.5L5.5 10.5L11.5 3.5" />
        </svg>
      </span>
      {label}
    </label>
  )
}

interface RadioGroupProps<T extends string> {
  name: string
  legend: ReactNode
  /** Keeps the legend for screen readers only, where a heading nearby already names the choice. */
  hideLegend?: boolean
  options: readonly T[]
  optionLabel?: (option: T) => ReactNode
  /** Controlled use: value and onChange. Uncontrolled use (a form read on submit): defaultValue. */
  value?: T
  defaultValue?: string
  onChange?: (value: T) => void
  disabled?: boolean
  className?: string
}

/** One choice from a short fixed list (2–4 options), all visible at once. */
export function RadioGroup<T extends string>({
  name,
  legend,
  hideLegend = false,
  options,
  optionLabel = (o) => o,
  value,
  defaultValue,
  onChange,
  disabled,
  className = '',
}: Readonly<RadioGroupProps<T>>) {
  const controlled = value !== undefined || (onChange !== undefined && defaultValue === undefined)
  const legendId = useId()
  // A div with role=radiogroup rather than a fieldset: a <legend> sits a few pixels higher
  // than the labels of the fields beside it. Radios sharing a name keep arrow-key movement.
  return (
    <div role="radiogroup" aria-labelledby={legendId} className={className}>
      <div id={legendId} className={hideLegend ? 'sr-only' : `leading-6 ${labelClass}`}>
        {legend}
      </div>
      {/* leading-6 and min-h-9 match a label line and a 36px field beside the group */}
      <div className="flex min-h-9 flex-wrap items-center gap-x-4 gap-y-2">
        {options.map((option) => (
          <label key={option} className="radio-label">
            <input
              type="radio"
              name={name}
              value={option}
              className="radio-input"
              disabled={disabled}
              {...(controlled ? { checked: value === option } : { defaultChecked: defaultValue === option })}
              onChange={() => onChange?.(option)}
            />
            <span className="radio-ring" aria-hidden="true">
              <span className="radio-dot" />
            </span>
            {optionLabel(option)}
          </label>
        ))}
      </div>
    </div>
  )
}
