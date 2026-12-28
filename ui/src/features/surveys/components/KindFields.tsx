import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'
import { TextArea } from '@/components/ui/TextArea'
import { Checkbox } from '@/components/ui/Toggles'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { DateBound, MultiSelect, Question } from '../api/types'
import { LIMITS } from '../model/enums'
import { ChoicesEditor } from './ChoicesEditor'
import { Field, TextField, WholeNumberField } from './parts'

interface Props {
  question: Question
  disabled?: boolean
  onChange: (question: Question) => void
}

const range = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, index) => from + index)

function NumberSelect({ label, value, from, to, disabled, onChange }: Readonly<{ label: string; value: number; from: number; to: number; disabled?: boolean; onChange: (value: number) => void }>) {
  return (
    <Field label={label}>
      <Select value={value} disabled={disabled} onChange={(chosen) => onChange(Number(chosen))}>
        {range(from, to).map((number) => (
          <option key={number} value={number}>
            {number}
          </option>
        ))}
      </Select>
    </Field>
  )
}

/** The part of a question's form that depends on its kind. */
export function KindFields({ question, disabled, onChange }: Readonly<Props>) {
  switch (question.kind) {
    case 'single_select':
      return (
        <ChoicesEditor title="Options" what="option" stem="o" choices={question.options} fewest={2} most={LIMITS.options} disabled={disabled} onChange={(options) => onChange({ ...question, options })} />
      )
    case 'multi_select':
      return <SeveralChoices question={question} disabled={disabled} onChange={onChange} />
    case 'likert_scale':
      return (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <NumberSelect label="Starts at" value={question.min_value} from={0} to={1} disabled={disabled} onChange={(min_value) => onChange({ ...question, min_value })} />
            <NumberSelect label="Ends at" value={question.max_value} from={3} to={10} disabled={disabled} onChange={(max_value) => onChange({ ...question, max_value })} />
            <TextField label="What the lowest means" value={question.min_label} maxLength={LIMITS.optionLabel} disabled={disabled} onChange={(min_label) => onChange({ ...question, min_label })} />
            <TextField label="What the highest means" value={question.max_label} maxLength={LIMITS.optionLabel} disabled={disabled} onChange={(max_label) => onChange({ ...question, max_label })} />
          </div>
          <Checkbox label="Offer “Not applicable”" checked={question.allow_na} disabled={disabled} onChange={(e) => onChange({ ...question, allow_na: e.target.checked })} />
        </div>
      )
    case 'numeric':
      return (
        <div className="grid gap-4 sm:grid-cols-2">
          <DecimalField label="Smallest" value={question.min_value} disabled={disabled} onChange={(min_value) => onChange({ ...question, min_value })} />
          <DecimalField label="Largest" value={question.max_value} disabled={disabled} onChange={(max_value) => onChange({ ...question, max_value })} />
          <NumberSelect label="Digits after the point" value={question.scale} from={0} to={LIMITS.scale} disabled={disabled} onChange={(scale) => onChange({ ...question, scale })} />
          <TextField label="Unit" value={question.unit} maxLength={20} placeholder="hours" disabled={disabled} onChange={(unit) => onChange({ ...question, unit })} />
        </div>
      )
    case 'date':
      return (
        <div className="space-y-4">
          <BoundField label="Earliest day" bound={question.earliest} disabled={disabled} onChange={(earliest) => onChange({ ...question, earliest })} />
          <BoundField label="Latest day" bound={question.latest} disabled={disabled} onChange={(latest) => onChange({ ...question, latest })} />
        </div>
      )
    case 'short_text':
    case 'long_text':
      return (
        <div className="space-y-2">
          <WholeNumberField
            label={`Most characters, up to ${question.kind === 'short_text' ? LIMITS.shortText : LIMITS.longText}`}
            value={question.max_length}
            disabled={disabled}
            onChange={(max_length) => onChange({ ...question, max_length })}
          />
          <p className="text-xs text-ink-soft">What people write can give them away, so an anonymous campaign cannot use a survey with this question.</p>
        </div>
      )
    case 'matrix_grid':
      return (
        <div className="space-y-4">
          <ChoicesEditor title="Rows" what="row" stem="r" choices={question.rows} fewest={1} most={LIMITS.rows} disabled={disabled} onChange={(rows) => onChange({ ...question, rows })} />
          <ChoicesEditor title="Columns" what="column" stem="o" choices={question.columns} fewest={2} most={LIMITS.columns} disabled={disabled} onChange={(columns) => onChange({ ...question, columns })} />
          <Checkbox label="Every row must be answered" checked={question.require_all_rows} disabled={disabled} onChange={(e) => onChange({ ...question, require_all_rows: e.target.checked })} />
        </div>
      )
    case 'evidence_reference':
      return (
        <div className="space-y-2">
          <NumberSelect label="Most files" value={question.max_files} from={1} to={LIMITS.files} disabled={disabled} onChange={(max_files) => onChange({ ...question, max_files })} />
          <p className="text-xs text-ink-soft">A file can name the person who made it, so an anonymous campaign cannot use a survey that asks for files.</p>
        </div>
      )
    case 'consent_acknowledgment':
      return (
        <div className="space-y-4">
          <Field label="Statement">
            <TextArea rows={6} maxLength={LIMITS.statement} value={question.statement_text} disabled={disabled} onChange={(e) => onChange({ ...question, statement_text: e.target.value })} />
          </Field>
          <TextField label="Version of the policy it belongs to" value={question.policy_version} maxLength={64} disabled={disabled} onChange={(policy_version) => onChange({ ...question, policy_version })} />
          <Checkbox label="It must be accepted to send the survey" checked={question.must_accept} disabled={disabled} onChange={(e) => onChange({ ...question, must_accept: e.target.checked })} />
        </div>
      )
  }
}

function DecimalField({ label, value, disabled, onChange }: Readonly<{ label: string; value: string; disabled?: boolean; onChange: (value: string) => void }>) {
  return (
    <Field label={label}>
      <input
        type="text"
        inputMode="decimal"
        autoComplete="off"
        maxLength={18}
        className={`${inputClass} tabular-nums`}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value.replace(/[^\d.-]/g, ''))}
      />
    </Field>
  )
}

function SeveralChoices({ question, disabled, onChange }: Readonly<{ question: MultiSelect; disabled?: boolean; onChange: (question: Question) => void }>) {
  const together = Math.max(question.options.length - question.exclusive.length, 1)
  return (
    <div className="space-y-4">
      <ChoicesEditor
        title="Options"
        what="option"
        stem="o"
        choices={question.options}
        fewest={2}
        most={LIMITS.options}
        disabled={disabled}
        onChange={(options) => onChange({ ...question, options, exclusive: question.exclusive.filter((id) => options.some((option) => option.id === id)) })}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <NumberSelect label="Fewest to choose" value={question.min_selected} from={1} to={together} disabled={disabled} onChange={(min_selected) => onChange({ ...question, min_selected })} />
        <Field label="Most to choose">
          <Select value={question.max_selected ?? ''} disabled={disabled} onChange={(chosen) => onChange({ ...question, max_selected: chosen ? Number(chosen) : null })}>
            <option value="">All of them</option>
            {range(1, together).map((number) => (
              <option key={number} value={number}>
                {number}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <div className="flex flex-col items-start gap-2">
        <p className={labelClass}>Can only be chosen alone, such as “None of these”</p>
        {question.options.map(({ id, label }, index) => (
          <Checkbox
            key={id}
            label={label || `Option ${index + 1}`}
            checked={question.exclusive.includes(id)}
            disabled={disabled}
            onChange={(e) => onChange({ ...question, exclusive: e.target.checked ? [...question.exclusive, id] : question.exclusive.filter((one) => one !== id) })}
          />
        ))}
      </div>
    </div>
  )
}

type BoundKind = 'none' | 'today' | 'on' | 'relative'

const boundKind = (bound: DateBound | null): BoundKind => {
  if (!bound) return 'none'
  if (bound.days_from_today === null) return 'on'
  return bound.days_from_today === 0 ? 'today' : 'relative'
}

function BoundField({ label, bound, disabled, onChange }: Readonly<{ label: string; bound: DateBound | null; disabled?: boolean; onChange: (bound: DateBound | null) => void }>) {
  const kind = boundKind(bound)
  const choose = (chosen: string) => {
    if (chosen === 'none') return onChange(null)
    if (chosen === 'on') return onChange({ on: '', days_from_today: null })
    onChange({ on: '', days_from_today: chosen === 'today' ? 0 : -365 })
  }
  const days = bound?.days_from_today ?? 0
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label={label}>
        <Select value={kind} disabled={disabled} onChange={choose}>
          <option value="none">Any day</option>
          <option value="today">The day it is answered</option>
          <option value="on">A fixed day</option>
          <option value="relative">Counted from the day it is answered</option>
        </Select>
      </Field>
      {kind === 'on' && (
        <Field label="Day">
          <DateField value={bound?.on ?? ''} disabled={disabled} onChange={(on) => onChange({ on, days_from_today: null })} />
        </Field>
      )}
      {kind === 'relative' && (
        <div className="grid grid-cols-2 gap-2">
          <WholeNumberField label="Days" value={Math.abs(days)} disabled={disabled} onChange={(amount) => onChange({ on: '', days_from_today: (days < 0 ? -1 : 1) * Math.max(amount, 1) })} />
          <Field label="Which way">
            <Select value={days < 0 ? 'before' : 'after'} disabled={disabled} onChange={(way) => onChange({ on: '', days_from_today: way === 'before' ? -Math.abs(days) : Math.abs(days) })}>
              <option value="before">Before</option>
              <option value="after">After</option>
            </Select>
          </Field>
        </div>
      )}
    </div>
  )
}
