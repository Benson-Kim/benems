import type { ReactNode } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { Button, IconButton } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { inputClass } from '@/lib/formStyles'
import { FULL_BPS, MAX_JUSTIFICATION, MAX_LABEL, MAX_STEPS, policiesFor } from '../model/rubricPreview'
import { blankScorer } from '../model/rubricDrafts'
import { MISSING_POLICIES, type Blank, type FactSpec, type MissingPolicy, type Parameter, type Scorer } from '../model/rubricTypes'
import { missingPolicies, percent, valueName } from '../model/rubricWords'
import { TextField } from './parts'
import { FactSelect, Labelled, WholeNumber } from './ruleFields'

interface Props {
  parameter: Parameter
  facts: readonly FactSpec[]
  onChange: (parameter: Parameter) => void
  onRemove: () => void
}

/** What earns points, how much it counts, and what happens when nobody knows the fact behind it. */
export function ParameterEditor({ parameter, facts, onChange, onRemove }: Readonly<Props>) {
  const set = (change: Partial<Parameter>) => onChange({ ...parameter, ...change })
  const spec = facts.find((one) => one.key === parameter.fact)
  const policies = spec ? policiesFor(spec) : MISSING_POLICIES
  const chooseFact = (next: FactSpec) => {
    const missing_policy = policiesFor(next).includes(parameter.missing_policy) ? parameter.missing_policy : 'REQUIRE_VERIFICATION'
    set({ fact: next.key, scorer: blankScorer(next), missing_policy })
  }
  return (
    <fieldset className="space-y-3 rounded-lg border border-line p-3">
      <legend className="sr-only">{parameter.label || 'Criterion'}</legend>
      <div className="flex items-end gap-2">
        <div className="min-w-0 flex-1">
          <Labelled label="Criterion">
            <input className={inputClass} value={parameter.label} maxLength={MAX_LABEL} onChange={(e) => set({ label: e.target.value })} />
          </Labelled>
        </div>
        <IconButton size="md" tone="danger" aria-label={`Remove ${parameter.label || 'this criterion'}`} onClick={onRemove}>
          <Trash2 aria-hidden="true" />
        </IconButton>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <FactSelect label="Fact" value={parameter.fact} facts={facts} onChange={chooseFact} />
        <WholeNumber
          label={`Weight in basis points${parameter.weight_bps ? `, ${percent(parameter.weight_bps)}` : ''}`}
          value={parameter.weight_bps}
          min={1}
          max={FULL_BPS}
          onChange={(weight_bps) => set({ weight_bps })}
        />
      </div>
      {spec && <ScorerEditor scorer={parameter.scorer} spec={spec} onChange={(scorer) => set({ scorer })} />}
      <Labelled label="When the fact is not known">
        <Select value={parameter.missing_policy} onChange={(policy) => set({ missing_policy: policy as MissingPolicy })}>
          {policies.map((policy) => (
            <option key={policy} value={policy}>
              {missingPolicies[policy].label}
            </option>
          ))}
        </Select>
      </Labelled>
      <p className="text-xs text-ink-soft">{missingPolicies[parameter.missing_policy].means}</p>
      {parameter.missing_policy === 'ZERO_POINTS' && (
        <TextField
          label="Why a missing fact earns nothing"
          value={parameter.missing_justification ?? ''}
          maxLength={MAX_JUSTIFICATION}
          rows={2}
          onChange={(missing_justification) => set({ missing_justification })}
        />
      )}
    </fieldset>
  )
}

const POINTS = 'Points, 0 to 10,000'
const Points = ({ label = POINTS, value, onChange }: Readonly<{ label?: string; value: Blank<number>; onChange: (value: Blank<number>) => void }>) => (
  <WholeNumber label={label} value={value} min={0} max={FULL_BPS} onChange={onChange} />
)

interface ScorerProps {
  scorer: Scorer
  spec: FactSpec
  onChange: (scorer: Scorer) => void
}

function ScorerEditor({ scorer, spec, onChange }: Readonly<ScorerProps>) {
  if (scorer.kind === 'boolean_points') {
    return (
      <div className="grid gap-3 sm:grid-cols-2">
        <Points label={`Yes: ${POINTS.toLowerCase()}`} value={scorer.true_bps} onChange={(true_bps) => onChange({ ...scorer, true_bps })} />
        <Points label={`No: ${POINTS.toLowerCase()}`} value={scorer.false_bps} onChange={(false_bps) => onChange({ ...scorer, false_bps })} />
      </div>
    )
  }
  if (scorer.kind === 'enum_points') {
    const rows = Object.entries(scorer.points)
    const setRows = (next: [string, Blank<number>][]) => onChange({ ...scorer, points: Object.fromEntries(next) })
    const free = spec.allowed.filter((value) => !(value in scorer.points))
    return (
      <div className="space-y-2">
        {rows.map(([value, points], index) => (
          <Step key={value} onRemove={rows.length > 1 ? () => setRows(rows.toSpliced(index, 1)) : undefined}>
            <Labelled label="Value">
              <Select value={value} onChange={(chosen) => setRows(rows.with(index, [chosen, points]))}>
                {[value, ...free].map((one) => (
                  <option key={one} value={one}>
                    {valueName(spec, one)}
                  </option>
                ))}
              </Select>
            </Labelled>
            <Points value={points} onChange={(next) => setRows(rows.with(index, [value, next]))} />
          </Step>
        ))}
        {free.length > 0 && <AddStep label="Add value" onClick={() => setRows([...rows, [free[0], null]])} />}
        <Points label={`Any other value: ${POINTS.toLowerCase()}`} value={scorer.otherwise_bps} onChange={(otherwise_bps) => onChange({ ...scorer, otherwise_bps })} />
      </div>
    )
  }
  return (
    <div className="space-y-2">
      <Labelled label="How points are given">
        <Select value={scorer.kind} onChange={(kind) => onChange(blankScorer(spec, kind as Scorer['kind']))}>
          <option value="band_table">In bands, each from a value up to the next</option>
          <option value="piecewise_linear_int">Along a line between values</option>
        </Select>
      </Labelled>
      {scorer.kind === 'band_table' ? (
        <NumberSteps
          label="From"
          spec={spec}
          least={1}
          steps={scorer.bands.map((band) => ({ at: band.from, points: band.points_bps }))}
          onChange={(steps) => onChange({ kind: 'band_table', bands: steps.map(({ at, points }) => ({ from: at, points_bps: points })) })}
        />
      ) : (
        <NumberSteps
          label="At"
          spec={spec}
          least={2}
          steps={scorer.points.map((point) => ({ at: point.x, points: point.points_bps }))}
          onChange={(steps) => onChange({ kind: 'piecewise_linear_int', points: steps.map(({ at, points }) => ({ x: at, points_bps: points })) })}
        />
      )}
    </div>
  )
}

interface NumberStep {
  at: Blank<number>
  points: Blank<number>
}

interface NumberStepsProps {
  label: string
  spec: FactSpec
  least: number
  steps: NumberStep[]
  onChange: (steps: NumberStep[]) => void
}

function NumberSteps({ label, spec, least, steps, onChange }: Readonly<NumberStepsProps>) {
  return (
    <>
      {steps.map((step, index) => (
        <Step key={index} onRemove={steps.length > least ? () => onChange(steps.toSpliced(index, 1)) : undefined}>
          <WholeNumber
            label={`${label}, ${spec.minimum} to ${spec.maximum.toLocaleString('en-GB')}`}
            value={step.at}
            min={spec.minimum}
            max={spec.maximum}
            onChange={(at) => onChange(steps.with(index, { ...step, at }))}
          />
          <Points value={step.points} onChange={(points) => onChange(steps.with(index, { ...step, points }))} />
        </Step>
      ))}
      {steps.length < MAX_STEPS && <AddStep label="Add step" onClick={() => onChange([...steps, { at: null, points: null }])} />}
    </>
  )
}

function Step({ onRemove, children }: Readonly<{ onRemove?: () => void; children: ReactNode }>) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_2.25rem] items-end gap-2">
      {children}
      {onRemove && (
        <IconButton size="md" aria-label="Remove this step" onClick={onRemove}>
          <Trash2 aria-hidden="true" />
        </IconButton>
      )}
    </div>
  )
}

const AddStep = ({ label, onClick }: Readonly<{ label: string; onClick: () => void }>) => (
  <Button size="sm" onClick={onClick}>
    <Plus aria-hidden="true" />
    {label}
  </Button>
)
