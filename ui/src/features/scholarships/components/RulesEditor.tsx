import { Plus } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { FULL_BPS, MAX_PARAMETERS } from '../model/rubricPreview'
import { asGroup, blankParameter, weightOf } from '../model/rubricDrafts'
import type { FactSpec, Rules } from '../model/rubricTypes'
import { GateEditor } from './GateEditor'
import { ParameterEditor } from './ParameterEditor'
import { Section } from './parts'

interface Props {
  rules: Rules
  facts: readonly FactSpec[]
  onChange: (rules: Rules) => void
}

const whole = (count: number) => count.toLocaleString('en-GB')

/** Says at once whether the weights make the exact whole they have to. */
export function WeightTotal({ total }: Readonly<{ total: number }>) {
  const left = FULL_BPS - total
  const note = left === 0 ? 'All of it is given out.' : left > 0 ? `${whole(left)} left to give.` : `${whole(-left)} too many.`
  return (
    <p role="status" className={`text-sm font-medium tabular-nums ${left === 0 ? 'text-success' : 'text-danger'}`}>
      Weights: {whole(total)} of {whole(FULL_BPS)} basis points. {note}
    </p>
  )
}

export function RulesEditor({ rules, facts, onChange }: Readonly<Props>) {
  const { gates, parameters } = rules
  const setParameters = (next: Rules['parameters']) => onChange({ ...rules, parameters: next })
  return (
    <div className="space-y-4">
      <Section title="Who is eligible">
        <GateEditor node={asGroup(gates)} facts={facts} onChange={(next) => onChange({ ...rules, gates: next })} />
      </Section>
      <Section title="What earns points" aside={<WeightTotal total={weightOf(parameters)} />}>
        {parameters.map((parameter, index) => (
          <ParameterEditor
            key={parameter.param_id}
            parameter={parameter}
            facts={facts}
            onChange={(next) => setParameters(parameters.with(index, next))}
            onRemove={() => setParameters(parameters.toSpliced(index, 1))}
          />
        ))}
        {parameters.length < MAX_PARAMETERS && (
          <Button size="sm" onClick={() => setParameters([...parameters, blankParameter(facts[0], parameters)])}>
            <Plus aria-hidden="true" />
            Add criterion
          </Button>
        )}
      </Section>
    </div>
  )
}
