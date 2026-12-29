import type { Ref } from 'react'
import { ChoiceGroup } from './ChoiceGroup'
import { aloneClass, inTrayClass, trayClass } from './choiceStyles'

interface Option {
  id: string
  label: string
}

interface ButtonProps {
  ref: Ref<HTMLLabelElement>
  name: string
  option: Option
  isChosen: boolean
  disabled?: boolean
  className: string
  onChange: (id: string) => void
}

/** A radio button that looks like a button, and stays a radio button for the keyboard and screen readers. */
export function ChoiceButton({ ref, name, option: { id, label }, isChosen, disabled, className, onChange }: Readonly<ButtonProps>) {
  return (
    <label ref={ref} className={className}>
      <input type="radio" name={name} value={id} className="radio-input" checked={isChosen} disabled={disabled} onChange={() => onChange(id)} />
      {label}
    </label>
  )
}

interface Props {
  name: string
  /** Names the choice for screen readers. The question above already shows it. */
  legend: string
  options: readonly Option[]
  value: string
  disabled?: boolean
  onChange: (id: string) => void
}

const MOST_PILLS = 6
const LONGEST_PILL = 24
/** More rows than this are shown in two columns. */
const ONE_COLUMN = 8

/** One choice from a list: side by side in a tray when there are few short ones, else as rows. */
export function ChoiceButtons({ name, legend, options, value, disabled, onChange }: Readonly<Props>) {
  const arePills = options.length <= MOST_PILLS && options.every(({ label }) => label.length <= LONGEST_PILL)
  const group = arePills ? `flex w-fit max-w-full flex-wrap ${trayClass}` : `grid gap-2 ${options.length > ONE_COLUMN ? 'sm:grid-cols-2' : ''}`
  return (
    <ChoiceGroup value={value} aria-label={legend} className={group} markerClass={arePills ? undefined : 'rounded-lg bg-action'}>
      {(register) =>
        options.map((option) => (
          <ChoiceButton
            key={option.id}
            ref={register(option.id)}
            name={name}
            option={option}
            isChosen={value === option.id}
            disabled={disabled}
            className={arePills ? `${inTrayClass} px-4` : aloneClass}
            onChange={onChange}
          />
        ))
      }
    </ChoiceGroup>
  )
}
