import { useId, type ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { TextArea } from '@/components/ui/TextArea'
import { Checkbox } from '@/components/ui/Toggles'
import { inputClass } from '@/lib/formStyles'
import type { Answer, MultiSelect, Question } from '../api/types'
import { isEmpty } from '../model/answers'
import { ChoiceButtons } from './ChoiceButtons'
import { GridAnswer } from './GridAnswer'
import { ScaleAnswer } from './ScaleAnswer'

interface Props {
  question: Question
  number: number
  /** The question and its help with earlier answers put in. Shown as text only, never as markup. */
  label: string
  help: string
  value: Answer | undefined
  problem?: string
  disabled?: boolean
  onChange: (value: Answer) => void
  /** Draws an answer made of files, which need the survey they are for. */
  files: (question: Extract<Question, { kind: 'evidence_reference' }>) => ReactNode
}

const RADIO_KINDS: readonly Question['kind'][] = ['single_select', 'likert_scale', 'matrix_grid', 'consent_acknowledgment']

const textOf = (value: Answer | undefined) => (typeof value === 'string' ? value : '')
const listOf = (value: Answer | undefined) => (Array.isArray(value) ? value : [])
const fieldsOf = (value: Answer | undefined) => (value && typeof value === 'object' && !Array.isArray(value) ? value : {})

export function QuestionField({ question, number, label, help, value, problem, disabled, onChange, files }: Readonly<Props>) {
  const id = useId()
  const describedBy = [help && `${id}-help`, problem && `${id}-problem`].filter(Boolean).join(' ') || undefined
  // A radio button cannot be switched off by itself, so an optional question needs another way back.
  const isClearable = !question.required && RADIO_KINDS.includes(question.kind)
  const isAnswered = value !== undefined && !isEmpty(value)
  return (
    <fieldset id={`question-${question.id}`} tabIndex={-1} aria-describedby={describedBy} className={`survey-fields min-w-0 space-y-3 rounded-xl border bg-surface p-4 outline-none sm:p-5 ${problem ? 'border-danger' : 'border-line'}`}>
      <legend className="sr-only">
        {label}
        {!question.required && ' (optional)'}
      </legend>
      <div className="space-y-1">
        <div className="flex items-start justify-between gap-3">
          <p aria-hidden="true" className="min-w-0 text-sm font-semibold wrap-break-word whitespace-pre-wrap text-ink">
            {number}. {label}
            {!question.required && <span className="ml-2 inline-block rounded-full bg-surface-muted px-2 py-0.5 align-middle text-[0.6875rem] font-medium text-ink-soft">Optional</span>}
          </p>
          {/* Keeps its room while hidden, so that choosing an answer does not move what is below it */}
          {isClearable && (
            <Button
              size="sm"
              variant="ghost"
              className={`-my-1.5 -mr-2 ${isAnswered ? '' : 'invisible'}`}
              disabled={disabled}
              aria-label="Clear this answer"
              onClick={(e) => {
                e.currentTarget.closest('fieldset')?.focus({ preventScroll: true })
                onChange(typeof value === 'string' ? '' : {})
              }}
            >
              Clear
            </Button>
          )}
        </div>
        {help && (
          <p id={`${id}-help`} className="text-xs wrap-break-word whitespace-pre-wrap text-ink-soft">
            {help}
          </p>
        )}
      </div>
      <Control id={id} question={question} label={label} value={value} disabled={disabled} onChange={onChange} files={files} />
      {problem && (
        <p id={`${id}-problem`} className="text-xs font-medium text-danger">
          {problem}
        </p>
      )}
    </fieldset>
  )
}

type ControlProps = Pick<Props, 'question' | 'label' | 'value' | 'disabled' | 'onChange' | 'files'> & { id: string }

function Control({ id, question, label, value, disabled, onChange, files }: Readonly<ControlProps>) {
  switch (question.kind) {
    case 'single_select':
      return <ChoiceButtons name={id} legend={label} options={question.options} value={textOf(value)} disabled={disabled} onChange={onChange} />
    case 'multi_select':
      return <Checkboxes question={question} chosen={listOf(value)} disabled={disabled} onChange={onChange} />
    case 'likert_scale':
      return <ScaleAnswer name={id} question={question} label={label} value={textOf(value)} disabled={disabled} onChange={onChange} />
    case 'numeric':
      return (
        <div className="flex items-center gap-2">
          <input
            type="text"
            inputMode={question.scale ? 'decimal' : 'numeric'}
            autoComplete="off"
            aria-label={label}
            className={`${inputClass} max-w-40 tabular-nums`}
            value={textOf(value)}
            maxLength={18}
            disabled={disabled}
            onChange={(e) => onChange(e.target.value)}
          />
          {question.unit && <span className="text-sm text-ink-soft">{question.unit}</span>}
        </div>
      )
    case 'date':
      return (
        <div className="max-w-56">
          <DateField aria-label={label} value={textOf(value)} disabled={disabled} onChange={onChange} />
        </div>
      )
    case 'short_text':
      return <input type="text" autoComplete="off" aria-label={label} className={inputClass} value={textOf(value)} maxLength={question.max_length} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
    case 'long_text':
      return <TextArea rows={3} hasQuietCount aria-label={label} value={textOf(value)} maxLength={question.max_length} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
    case 'matrix_grid':
      return <GridAnswer name={id} question={question} chosen={fieldsOf(value)} disabled={disabled} onChange={onChange} />
    case 'evidence_reference':
      return files(question)
    case 'consent_acknowledgment':
      return (
        <div className="space-y-3">
          <p className="max-h-60 overflow-y-auto rounded-lg bg-surface-muted p-3 text-sm wrap-break-word whitespace-pre-wrap text-ink">{question.statement_text}</p>
          <ChoiceButtons
            name={id}
            legend={label}
            options={[
              { id: 'yes', label: 'I accept' },
              { id: 'no', label: 'I do not accept' },
            ]}
            value={acceptance(fieldsOf(value).accepted) ?? ''}
            disabled={disabled}
            onChange={(option) => onChange({ accepted: option === 'yes', statement_sha256: question.statement_sha256 })}
          />
        </div>
      )
  }
}

function acceptance(accepted: string | boolean | undefined): 'yes' | 'no' | undefined {
  if (accepted === undefined) return undefined
  return accepted === true ? 'yes' : 'no'
}

function Checkboxes({ question, chosen, disabled, onChange }: Readonly<{ question: MultiSelect; chosen: string[]; disabled?: boolean; onChange: (value: Answer) => void }>) {
  const toggle = (id: string) => {
    if (chosen.includes(id)) return onChange(chosen.filter((one) => one !== id))
    // An option such as "None of these" stands alone, so choosing it clears the rest, and the other way round.
    onChange(question.exclusive.includes(id) ? [id] : [...chosen.filter((one) => !question.exclusive.includes(one)), id])
  }
  return (
    <div className="flex flex-col items-start sm:gap-1">
      {question.options.map((option) => (
        <Checkbox key={option.id} className="min-h-11 text-sm sm:min-h-9" label={option.label} checked={chosen.includes(option.id)} disabled={disabled} onChange={() => toggle(option.id)} />
      ))}
    </div>
  )
}
