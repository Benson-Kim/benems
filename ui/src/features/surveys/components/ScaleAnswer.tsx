import type { Answer, LikertScale } from '../api/types'
import { NOT_APPLICABLE, scalePoints } from '../model/logic'
import { ChoiceButton } from './ChoiceButtons'

interface Props {
  name: string
  question: LikertScale
  label: string
  value: string
  disabled?: boolean
  onChange: (value: Answer) => void
}

/** The points of a scale in one row, with what its ends mean right under them. */
export function ScaleAnswer({ name, question, label, value, disabled, onChange }: Readonly<Props>) {
  const { min_value, max_value, min_label, max_label } = question
  const ends = [min_label && `${min_value} is “${min_label}”`, max_label && `${max_value} is “${max_label}”`].filter(Boolean).join(', ')
  const points = scalePoints(question)
  const button = (id: string, text: string, className: string) => (
    <ChoiceButton key={id} name={name} option={{ id, label: text }} isChosen={value === id} disabled={disabled} className={className} onChange={onChange} />
  )
  return (
    <div role="radiogroup" aria-label={ends ? `${label} (${ends})` : label} className="max-w-md space-y-1.5">
      <div className="flex gap-1 sm:gap-1.5">{points.filter((id) => id !== NOT_APPLICABLE).map((id) => button(id, id, 'min-w-0 flex-1 justify-center rounded-lg tabular-nums'))}</div>
      {ends && (
        <p aria-hidden="true" className="flex justify-between gap-4 text-xs text-ink-soft">
          <span>{min_label}</span>
          <span className="text-right">{max_label}</span>
        </p>
      )}
      {points.includes(NOT_APPLICABLE) && <div className="flex pt-1">{button(NOT_APPLICABLE, 'Not applicable', 'rounded-full px-5 py-1.5')}</div>}
    </div>
  )
}
