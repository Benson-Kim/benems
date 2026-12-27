import { Plus, X } from 'lucide-react'
import { Button, IconButton } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { MultiSelect } from '@/components/ui/MultiSelect'
import { Select } from '@/components/ui/Select'
import { inputClass } from '@/lib/formStyles'
import type { Condition, GroupOperator, LeafOperator, Question } from '../api/types'
import { comparison, groupOf } from '../model/drafts'
import { LIMITS, operatorLabels } from '../model/enums'
import { allowedOperators, isGroup, sizeOf, takesOneValue, valuesOf } from '../model/logic'

interface Props {
  condition: Condition
  /** The questions before the one this condition is for, with their numbers. */
  earlier: readonly { question: Question; number: number }[]
  disabled?: boolean
  onChange: (condition: Condition | null) => void
}

const groupWords: Record<GroupOperator, string> = { all: 'All of these are true', any: 'At least one of these is true', not: 'This is not true' }

export function ConditionEditor({ condition, earlier, disabled, onChange }: Readonly<Props>) {
  const nearest = earlier.at(-1)?.question
  return (
    <div className="space-y-3">
      <Part condition={condition} earlier={earlier} disabled={disabled} onChange={onChange} depth={1} room={LIMITS.partsPerRule - sizeOf(condition)} />
      {nearest && !isGroup(condition) && (
        <Button size="sm" disabled={disabled} onClick={() => onChange(groupOf('all', [condition, comparison(nearest)]))}>
          <Plus className="size-3.5" aria-hidden="true" />
          Add a comparison
        </Button>
      )}
    </div>
  )
}

type PartProps = Props & {
  depth: number
  /** How many more parts the whole condition can hold. */
  room: number
}

function Part(props: Readonly<PartProps>) {
  return isGroup(props.condition) ? <Group {...props} /> : <Leaf {...props} />
}

function Group({ condition, earlier, disabled, depth, room, onChange }: Readonly<PartProps>) {
  const isFull = room < 1 || depth >= LIMITS.depth || (condition.op === 'not' && condition.of.length > 0)
  const first = earlier.at(-1)?.question
  const add = (part: Condition) => onChange({ ...condition, of: [...condition.of, part] })
  const change = (index: number, part: Condition | null) => {
    const of = condition.of.flatMap((one, at) => (at === index ? (part ?? []) : one))
    onChange(of.length ? { ...condition, of } : null)
  }
  return (
    <div className="space-y-3 rounded-lg border border-line p-3">
      <div className="flex items-center gap-2">
        <div className="min-w-0 flex-1">
          <Select aria-label="How the parts count together" value={condition.op} disabled={disabled} onChange={(op) => onChange({ ...condition, op: op as GroupOperator })}>
            <option value="all">{groupWords.all}</option>
            <option value="any">{groupWords.any}</option>
            {condition.of.length === 1 && <option value="not">{groupWords.not}</option>}
          </Select>
        </div>
        <RemovePart disabled={disabled} onRemove={() => onChange(null)} />
      </div>
      {condition.of.map((part, index) => (
        <Part key={index} condition={part} earlier={earlier} disabled={disabled} depth={depth + 1} room={room} onChange={(changed) => change(index, changed)} />
      ))}
      {first && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={disabled || isFull} onClick={() => add(comparison(first))}>
            <Plus className="size-3.5" aria-hidden="true" />
            Add a comparison
          </Button>
          <Button size="sm" disabled={disabled || isFull || room < 2 || depth + 1 >= LIMITS.depth} onClick={() => add(groupOf('any', [comparison(first)]))}>
            <Plus className="size-3.5" aria-hidden="true" />
            Add a group
          </Button>
        </div>
      )}
    </div>
  )
}

const RemovePart = ({ disabled, onRemove }: Readonly<{ disabled?: boolean; onRemove: () => void }>) => (
  <IconButton aria-label="Remove this part" disabled={disabled} onClick={onRemove}>
    <X className="size-4" aria-hidden="true" />
  </IconButton>
)

function Leaf({ condition, earlier, disabled, onChange }: Readonly<PartProps>) {
  const question = earlier.find((one) => one.question.id === condition.question)?.question
  return (
    <div className="flex items-start gap-2">
      <div className="grid min-w-0 flex-1 gap-2 sm:grid-cols-2">
        <Select
          aria-label="Question"
          searchable
          value={question ? condition.question : ''}
          disabled={disabled}
          placeholder="Choose an earlier question"
          onChange={(id) => {
            const chosen = earlier.find((one) => one.question.id === id)
            if (chosen) onChange(comparison(chosen.question))
          }}
        >
          {earlier.map(({ question: one, number }) => (
            <option key={one.id} value={one.id}>
              {`${number}. ${one.label || 'Untitled question'}`}
            </option>
          ))}
        </Select>
        {question && (
          <>
            <Select aria-label="Comparison" value={condition.op} disabled={disabled} onChange={(op) => onChange(comparison(question, op as LeafOperator))}>
              {allowedOperators(question).map((op) => (
                <option key={op} value={op}>
                  {operatorLabels[op]}
                </option>
              ))}
            </Select>
            <ValueField question={question} condition={condition} disabled={disabled} onChange={onChange} />
          </>
        )}
      </div>
      <RemovePart disabled={disabled} onRemove={() => onChange(null)} />
    </div>
  )
}

function ValueField({ question, condition, disabled, onChange }: Readonly<{ question: Question; condition: Condition; disabled?: boolean; onChange: (condition: Condition) => void }>) {
  if (condition.op === 'is_answered' || condition.op === 'is_not_answered') return null
  const choices = valuesOf(question)
  const isOne = takesOneValue(condition.op)
  if (!isOne && choices) {
    return (
      <div className="sm:col-span-2">
        <MultiSelect
          label="Answers"
          values={condition.values}
          options={choices.map(({ id, label }) => ({ value: id, label: label || id }))}
          disabled={disabled}
          onChange={(values) => onChange({ ...condition, values })}
        />
      </div>
    )
  }
  if (!isOne) {
    return (
      <input
        type="text"
        autoComplete="off"
        aria-label="Values, separated by commas"
        placeholder="Values, separated by commas"
        className={`${inputClass} sm:col-span-2`}
        value={condition.values.join(',')}
        disabled={disabled}
        onChange={(e) => onChange({ ...condition, values: [...new Set(e.target.value.split(',').map((value) => value.trim()))] })}
      />
    )
  }
  const set = (value: string) => onChange({ ...condition, value })
  if (question.kind === 'date') return <DateField aria-label="Day" value={condition.value} disabled={disabled} onChange={set} />
  if (!choices) return <input type="text" inputMode="decimal" autoComplete="off" aria-label="Value" className={`${inputClass} tabular-nums`} value={condition.value} disabled={disabled} onChange={(e) => set(e.target.value.trim())} />
  return (
    <Select aria-label="Answer" value={condition.value} disabled={disabled} onChange={set}>
      {choices.map(({ id, label }) => (
        <option key={id} value={id}>
          {label || id}
        </option>
      ))}
    </Select>
  )
}
