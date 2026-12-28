import { useId, type ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { TextArea } from '@/components/ui/TextArea'
import { Checkbox, RadioGroup } from '@/components/ui/Toggles'
import { inputClass } from '@/lib/formStyles'
import type { Answer, MatrixGrid, MultiSelect, Question } from '../api/types'
import { isEmpty } from '../model/answers'
import { NOT_APPLICABLE, scalePoints } from '../model/logic'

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
  const isChosenForGood = !question.required && RADIO_KINDS.includes(question.kind) && value !== undefined && !isEmpty(value)
  return (
    <fieldset id={`question-${question.id}`} tabIndex={-1} aria-describedby={describedBy} className="min-w-0 space-y-3 rounded-xl border border-line bg-surface p-4 outline-none sm:p-5">
      <legend className="sr-only">{label}</legend>
      <div className="space-y-1">
        <p aria-hidden="true" className="text-sm font-semibold wrap-break-word whitespace-pre-wrap text-ink">
          {number}. {label}
          {!question.required && <span className="font-normal text-ink-soft"> (optional)</span>}
        </p>
        {help && (
          <p id={`${id}-help`} className="text-xs wrap-break-word whitespace-pre-wrap text-ink-soft">
            {help}
          </p>
        )}
      </div>
      <Control id={id} question={question} label={label} value={value} disabled={disabled} onChange={onChange} files={files} />
      {isChosenForGood && (
        <Button size="sm" disabled={disabled} onClick={() => onChange(typeof value === 'string' ? '' : {})}>
          Clear this answer
        </Button>
      )}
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
      return (
        <RadioGroup
          name={id}
          legend={label}
          hideLegend
          options={question.options.map((option) => option.id)}
          optionLabel={(chosen) => question.options.find((option) => option.id === chosen)?.label}
          value={textOf(value)}
          disabled={disabled}
          onChange={onChange}
        />
      )
    case 'multi_select':
      return <Checkboxes question={question} chosen={listOf(value)} disabled={disabled} onChange={onChange} />
    case 'likert_scale':
      return (
        <div className="space-y-2">
          <RadioGroup
            name={id}
            legend={label}
            hideLegend
            options={scalePoints(question)}
            optionLabel={(point) => (point === NOT_APPLICABLE ? 'Not applicable' : point)}
            value={textOf(value)}
            disabled={disabled}
            onChange={onChange}
          />
          {(question.min_label || question.max_label) && (
            <p className="text-xs text-ink-soft">
              {[question.min_label && `${question.min_value} is “${question.min_label}”`, question.max_label && `${question.max_value} is “${question.max_label}”`].filter(Boolean).join(', ')}
            </p>
          )}
        </div>
      )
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
      return <TextArea rows={5} aria-label={label} value={textOf(value)} maxLength={question.max_length} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
    case 'matrix_grid':
      return <Grid name={id} question={question} chosen={fieldsOf(value)} disabled={disabled} onChange={onChange} />
    case 'evidence_reference':
      return files(question)
    case 'consent_acknowledgment':
      return (
        <div className="space-y-3">
          <p className="max-h-60 overflow-y-auto rounded-lg bg-surface-muted p-3 text-sm wrap-break-word whitespace-pre-wrap text-ink">{question.statement_text}</p>
          <RadioGroup
            name={id}
            legend={label}
            hideLegend
            options={['yes', 'no']}
            optionLabel={(option) => (option === 'yes' ? 'I accept' : 'I do not accept')}
            value={acceptance(fieldsOf(value).accepted)}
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
    <div className="flex flex-col items-start gap-2">
      {question.options.map((option) => (
        <Checkbox key={option.id} label={option.label} checked={chosen.includes(option.id)} disabled={disabled} onChange={() => toggle(option.id)} />
      ))}
    </div>
  )
}

/** One row at a time instead of a wide table, so it fits a phone. */
function Grid({ name, question, chosen, disabled, onChange }: Readonly<{ name: string; question: MatrixGrid; chosen: Record<string, string | boolean>; disabled?: boolean; onChange: (value: Answer) => void }>) {
  return (
    <div className="space-y-4">
      {question.rows.map((row) => (
        <RadioGroup
          key={row.id}
          name={`${name}-${row.id}`}
          legend={row.label}
          options={question.columns.map((column) => column.id)}
          optionLabel={(id) => question.columns.find((column) => column.id === id)?.label}
          value={String(chosen[row.id] ?? '')}
          disabled={disabled}
          onChange={(column) => onChange({ ...chosen, [row.id]: column })}
        />
      ))}
    </div>
  )
}
