import type { Answer, LikertScale } from '../api/types'
import { NOT_APPLICABLE, scalePoints } from '../model/logic'
import { ChoiceButton } from './ChoiceButtons'
import { ChoiceGroup } from './ChoiceGroup'
import { aloneClass, inTrayClass, trayClass } from './choiceStyles'

interface Props {
  name: string
  question: LikertScale
  label: string
  value: string
  disabled?: boolean
  onChange: (value: Answer) => void
}

/** More points than this may take two rows on a phone, so the ends are then named by their number. */
const ONE_ROW = 7

/** The points of a scale side by side, with what its ends mean right under them. */
export function ScaleAnswer({ name, question, label, value, disabled, onChange }: Readonly<Props>) {
  const { min_value, max_value, min_label, max_label } = question
  const ends = [min_label && `${min_value} is “${min_label}”`, max_label && `${max_value} is “${max_label}”`].filter(Boolean).join(', ')
  const points = scalePoints(question)
  const numbers = points.filter((id) => id !== NOT_APPLICABLE)
  const endWords = (point: number, words: string) => (words && numbers.length > ONE_ROW ? `${point}: ${words}` : words)
  return (
    <ChoiceGroup value={value} aria-label={ends ? `${label} (${ends})` : label} className="max-w-md">
      {(register) => {
        const button = (id: string, text: string, className: string) => (
          <ChoiceButton key={id} ref={register(id)} name={name} option={{ id, label: text }} isChosen={value === id} disabled={disabled} className={className} onChange={onChange} />
        )
        return (
          <>
            <div className={`grid grid-cols-[repeat(auto-fit,minmax(2.25rem,1fr))] gap-0.5 sm:grid-cols-[repeat(auto-fit,minmax(2rem,1fr))] ${trayClass}`}>
              {numbers.map((id) => button(id, id, `${inTrayClass} tabular-nums`))}
            </div>
            {ends && (
              <p aria-hidden="true" className="mt-1.5 flex justify-between gap-4 text-xs text-ink-soft">
                <span>{endWords(min_value, min_label)}</span>
                <span className="text-right">{endWords(max_value, max_label)}</span>
              </p>
            )}
            {points.includes(NOT_APPLICABLE) && <div className="mt-2.5 flex">{button(NOT_APPLICABLE, 'Not applicable', aloneClass)}</div>}
          </>
        )
      }}
    </ChoiceGroup>
  )
}
