import { conditionName, gateLines } from '../model/rubricDrafts'
import type { FactSpec, Parameter, Rules } from '../model/rubricTypes'
import { factName, missingPolicies, percent, plainLabel, valueName } from '../model/rubricWords'

const INDENTS = ['', 'pl-4', 'pl-8', 'pl-12', 'pl-16', 'pl-20', 'pl-24']
const points = (count: number | null) => percent(count ?? 0)

function scoring({ scorer }: Parameter, spec: FactSpec | undefined): string {
  switch (scorer.kind) {
    case 'band_table':
      return scorer.bands.map((band) => `from ${valueName(spec, band.from)}: ${points(band.points_bps)}`).join('; ')
    case 'piecewise_linear_int':
      return `${scorer.points.map((point) => `at ${valueName(spec, point.x)}: ${points(point.points_bps)}`).join('; ')}, and in between along a line`
    case 'enum_points':
      return [...Object.entries(scorer.points).map(([value, count]) => `${valueName(spec, value)}: ${points(count)}`), `anything else: ${points(scorer.otherwise_bps)}`].join('; ')
    case 'boolean_points':
      return `Yes: ${points(scorer.true_bps)}; No: ${points(scorer.false_bps)}`
  }
}

/** Rules in words, for someone who only reads them or is about to approve them. */
export function RulesView({ rules, facts }: Readonly<{ rules: Rules; facts: readonly FactSpec[] }>) {
  const specOf = (key: string) => facts.find((spec) => spec.key === key)
  const nameFact = (key: string) => {
    const spec = specOf(key)
    return spec ? factName(spec) : key
  }
  const lines = gateLines(rules.gates, (condition) => conditionName(condition, nameFact, (key, value) => valueName(specOf(key), value)))
  return (
    <div className="space-y-3 text-sm text-ink">
      <div>
        <h4 className="text-xs font-medium text-ink-soft">Who is eligible</h4>
        <ul>
          {lines.map((line, index) => (
            <li key={index} className={INDENTS[Math.min(line.depth, INDENTS.length - 1)]}>
              {line.text}
            </li>
          ))}
        </ul>
      </div>
      <div>
        <h4 className="text-xs font-medium text-ink-soft">What earns points</h4>
        <ul className="space-y-2">
          {rules.parameters.map((one) => (
            <li key={one.param_id}>
              <span className="font-medium">
                {plainLabel(one.label)}, {percent(one.weight_bps ?? 0)}
              </span>
              <span className="block text-xs text-ink-soft">
                {nameFact(one.fact)}. Points: {scoring(one, specOf(one.fact))}.
              </span>
              <span className="block text-xs text-ink-soft">
                When not known: {missingPolicies[one.missing_policy].label.toLowerCase()}.{one.missing_justification ? ` ${one.missing_justification}` : ''}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
