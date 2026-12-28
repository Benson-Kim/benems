import { choiceClass } from './choiceStyles'

interface Option {
  id: string
  label: string
}

interface ButtonProps {
  name: string
  option: Option
  isChosen: boolean
  disabled?: boolean
  className: string
  onChange: (id: string) => void
}

/** A radio button that looks like a button, and stays a radio button for the keyboard and screen readers. */
export function ChoiceButton({ name, option: { id, label }, isChosen, disabled, className, onChange }: Readonly<ButtonProps>) {
  return (
    <label className={`${choiceClass} sm:min-h-10 ${className}`}>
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

/** One choice from a list: side by side when there are few short ones, else as rows. */
export function ChoiceButtons({ name, legend, options, value, disabled, onChange }: Readonly<Props>) {
  const arePills = options.length <= MOST_PILLS && options.every(({ label }) => label.length <= LONGEST_PILL)
  const group = arePills ? 'flex flex-wrap gap-2' : `grid gap-2 ${options.length > ONE_COLUMN ? 'sm:grid-cols-2' : ''}`
  const button = arePills ? 'rounded-full px-5 py-1.5' : 'rounded-lg px-4 py-2 wrap-anywhere'
  return (
    <div role="radiogroup" aria-label={legend} className={group}>
      {options.map((option) => (
        <ChoiceButton key={option.id} name={name} option={option} isChosen={value === option.id} disabled={disabled} className={button} onChange={onChange} />
      ))}
    </div>
  )
}
