import { Plus, Trash2 } from 'lucide-react'
import { Button, IconButton } from '@/components/ui/Button'
import { MultiSelect } from '@/components/ui/MultiSelect'
import { Select } from '@/components/ui/Select'
import { Checkbox } from '@/components/ui/Toggles'
import { MAX_DEPTH } from '../model/rubricPreview'
import { blankCondition, conditionOf, opsFor, type Condition, type ConditionOp } from '../model/rubricDrafts'
import type { FactSpec, GateNode, GroupOp } from '../model/rubricTypes'
import { conditionWords, valueName } from '../model/rubricWords'
import { FactSelect, FactValueField, Labelled } from './ruleFields'

interface NodeProps {
  node: GateNode
  facts: readonly FactSpec[]
  onChange: (node: GateNode) => void
  onRemove?: () => void
  depth?: number
}

/** One condition or group of conditions, and whether it must hold or must not. */
export function GateEditor({ node, facts, onChange, onRemove, depth = 1 }: Readonly<NodeProps>) {
  const isReversed = node.op === 'not'
  const inner = isReversed ? node.arg : node
  const change = (next: GateNode) => onChange(isReversed ? { op: 'not', arg: next } : next)
  const innerDepth = isReversed ? depth + 1 : depth
  return (
    <div className="space-y-3 rounded-lg border border-line p-3">
      <div className="flex items-start justify-between gap-2">
        <Checkbox label="Must not hold" checked={isReversed} onChange={() => onChange(isReversed ? node.arg : { op: 'not', arg: node })} />
        {onRemove && (
          <IconButton tone="danger" aria-label="Remove this condition" onClick={onRemove}>
            <Trash2 aria-hidden="true" />
          </IconButton>
        )}
      </div>
      {'args' in inner ? (
        <GroupEditor node={inner} facts={facts} onChange={change} depth={innerDepth} />
      ) : 'arg' in inner ? (
        <GateEditor node={inner} facts={facts} onChange={change} depth={innerDepth} />
      ) : (
        <ConditionEditor node={inner} facts={facts} onChange={change} />
      )}
    </div>
  )
}

interface GroupProps extends Omit<NodeProps, 'node' | 'onRemove'> {
  node: { op: GroupOp; args: GateNode[] }
  depth: number
}

function GroupEditor({ node, facts, onChange, depth }: Readonly<GroupProps>) {
  const setArgs = (args: GateNode[]) => onChange({ ...node, args })
  const canNest = depth < MAX_DEPTH
  return (
    <div className="space-y-3">
      <Labelled label={depth === 1 ? 'An applicant is eligible when' : 'This holds when'}>
        <Select value={node.op} onChange={(op) => onChange({ ...node, op: op as GroupOp })}>
          <option value="and">All of these hold</option>
          <option value="or">At least one of these holds</option>
        </Select>
      </Labelled>
      {node.args.map((arg, index) => (
        <GateEditor
          // Conditions have no identity of their own, and none keeps state.
          key={index}
          node={arg}
          facts={facts}
          depth={depth + 1}
          onChange={(next) => setArgs(node.args.with(index, next))}
          onRemove={node.args.length > 1 ? () => setArgs(node.args.toSpliced(index, 1)) : undefined}
        />
      ))}
      {canNest && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => setArgs([...node.args, blankCondition(facts)])}>
            <Plus aria-hidden="true" />
            Add condition
          </Button>
          <Button size="sm" onClick={() => setArgs([...node.args, { op: 'or', args: [blankCondition(facts)] }])}>
            <Plus aria-hidden="true" />
            Add group
          </Button>
        </div>
      )}
    </div>
  )
}

interface ConditionProps {
  node: Condition
  facts: readonly FactSpec[]
  onChange: (node: GateNode) => void
}

function ConditionEditor({ node, facts, onChange }: Readonly<ConditionProps>) {
  const spec = facts.find((one) => one.key === node.fact)
  if (!spec) return <p className="text-sm text-danger">This condition uses a fact that is no longer listed. Remove it.</p>
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <FactSelect label="Fact" value={node.fact} facts={facts} onChange={(next) => onChange(conditionOf(next, node.op, node))} />
      <Labelled label="Condition">
        <Select value={node.op} onChange={(op) => onChange(conditionOf(spec, op as ConditionOp, node))}>
          {opsFor(spec).map((op) => (
            <option key={op} value={op}>
              {conditionWords[op]}
            </option>
          ))}
        </Select>
      </Labelled>
      {'value' in node && <FactValueField label="Value" spec={spec} value={node.value} onChange={(value) => onChange({ ...node, value })} />}
      {'values' in node && (
        <div className="sm:col-span-2">
          <MultiSelect
            label="Values"
            values={node.values.map(String)}
            options={spec.allowed.map((value) => ({ value, label: valueName(spec, value) }))}
            onChange={(values) => onChange({ ...node, values })}
          />
        </div>
      )}
    </div>
  )
}
