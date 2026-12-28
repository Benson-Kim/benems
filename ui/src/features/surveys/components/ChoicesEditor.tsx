import { ArrowDown, ArrowUp, Plus, X } from 'lucide-react'
import { Button, IconButton } from '@/components/ui/Button'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { Choice } from '../api/types'
import { freeId } from '../model/drafts'
import { LIMITS } from '../model/enums'

interface Props {
  title: string
  /** Names one of them, for example "option". */
  what: string
  /** Letter that new ids start with. */
  stem: string
  choices: Choice[]
  fewest: number
  most: number
  disabled?: boolean
  onChange: (choices: Choice[]) => void
}

const swapped = (choices: Choice[], index: number) => [...choices.slice(0, index), choices[index + 1], choices[index], ...choices.slice(index + 2)]

export function ChoicesEditor({ title, what, stem, choices, fewest, most, disabled, onChange }: Readonly<Props>) {
  return (
    <div className="space-y-2">
      <p className={labelClass}>{title}</p>
      {choices.map((choice, index) => (
        <div key={choice.id} className="flex items-center gap-2">
          <input
            type="text"
            autoComplete="off"
            aria-label={`Text of ${what} ${index + 1}`}
            className={inputClass}
            maxLength={LIMITS.optionLabel}
            value={choice.label}
            disabled={disabled}
            onChange={(e) => onChange(choices.map((one) => (one.id === choice.id ? { ...one, label: e.target.value } : one)))}
          />
          <IconButton aria-label={`Move ${what} ${index + 1} up`} disabled={disabled || index === 0} onClick={() => onChange(swapped(choices, index - 1))}>
            <ArrowUp className="size-4" aria-hidden="true" />
          </IconButton>
          <IconButton aria-label={`Move ${what} ${index + 1} down`} disabled={disabled || index === choices.length - 1} onClick={() => onChange(swapped(choices, index))}>
            <ArrowDown className="size-4" aria-hidden="true" />
          </IconButton>
          <IconButton aria-label={`Remove ${what} ${index + 1}`} disabled={disabled || choices.length <= fewest} onClick={() => onChange(choices.filter((one) => one.id !== choice.id))}>
            <X className="size-4" aria-hidden="true" />
          </IconButton>
        </div>
      ))}
      <Button
        size="sm"
        disabled={disabled || choices.length >= most}
        onClick={() =>
          onChange([
            ...choices,
            {
              id: freeId(
                stem,
                choices.map(({ id }) => id),
              ),
              label: '',
            },
          ])
        }
      >
        <Plus className="size-3.5" aria-hidden="true" />
        Add {what}
      </Button>
    </div>
  )
}
