import { firstProblem, longTextProblem, type Problem } from './validation'
import { FULL_BPS, readRubric, RubricProblem } from './rubricPreview'
import type { Blank, FactSpec, FactValue, GateNode, Parameter, Rules, Scorer } from './rubricTypes'
import { conditionWords, factLabel } from './rubricWords'

export type Condition = Exclude<GateNode, { op: 'and' | 'or' | 'not' }>
export type ConditionOp = Condition['op']

const COMPARE_OPS: Record<FactSpec['type'], ConditionOp[]> = {
  enum: ['eq', 'neq', 'in'],
  boolean: ['eq'],
  integer: ['gte', 'lte', 'gt', 'lt', 'eq', 'neq'],
}
export const opsFor = (spec: FactSpec): ConditionOp[] => [...COMPARE_OPS[spec.type], 'exists', 'is_verified']

const firstValue = (spec: FactSpec): Blank<FactValue> => (spec.type === 'boolean' ? true : spec.type === 'enum' ? (spec.allowed[0] ?? null) : null)

/** The condition with another fact or comparison, keeping the value where it still makes sense. */
export function conditionOf(spec: FactSpec, op: ConditionOp, before?: Condition): Condition {
  const known = opsFor(spec).includes(op) ? op : COMPARE_OPS[spec.type][0]
  const isSameFact = before?.fact === spec.key
  const values = !isSameFact ? [] : 'values' in before ? before.values : 'value' in before ? [before.value] : []
  if (known === 'exists' || known === 'is_verified') return { op: known, fact: spec.key }
  if (known === 'in') return { op: known, fact: spec.key, values: values.filter((value) => value !== null) }
  return { op: known, fact: spec.key, value: values[0] ?? firstValue(spec) }
}

export const blankCondition = (facts: readonly FactSpec[]): Condition => conditionOf(facts[0], COMPARE_OPS[facts[0].type][0])

export function blankScorer(spec: FactSpec, kind?: Scorer['kind']): Scorer {
  if (spec.type === 'boolean') return { kind: 'boolean_points', true_bps: FULL_BPS, false_bps: 0 }
  if (spec.type === 'enum') return { kind: 'enum_points', points: { [spec.allowed[0]]: FULL_BPS }, otherwise_bps: 0 }
  if (kind === 'piecewise_linear_int') {
    return { kind, points: [{ x: spec.minimum, points_bps: 0 }, { x: spec.maximum, points_bps: FULL_BPS }] }
  }
  return { kind: 'band_table', bands: [{ from: spec.minimum, points_bps: 0 }] }
}

export const weightOf = (parameters: readonly Parameter[]) => parameters.reduce((sum, one) => sum + (one.weight_bps ?? 0), 0)

export function blankParameter(spec: FactSpec, others: readonly Parameter[]): Parameter {
  const taken = new Set(others.map((one) => one.param_id))
  let number = others.length + 1
  while (taken.has(`criterion_${number}`)) number += 1
  const left = FULL_BPS - weightOf(others)
  return {
    param_id: `criterion_${number}`,
    label: factLabel(spec),
    fact: spec.key,
    weight_bps: left > 0 ? left : null,
    missing_policy: 'REQUIRE_VERIFICATION',
    scorer: blankScorer(spec),
  }
}

export const blankRules = (facts: readonly FactSpec[]): Rules => ({ gates: { op: 'and', args: [blankCondition(facts)] }, parameters: [] })

/** Rules may be a single condition, which leaves nowhere to add a second one. */
export const asGroup = (gates: GateNode): GateNode => ('args' in gates ? gates : { op: 'and', args: [gates] })

/** As they are sent: a justification goes only with the choice that needs one. */
export const settledRules = ({ gates, parameters }: Rules): Rules => ({
  gates,
  parameters: parameters.map(({ missing_justification, ...rest }) =>
    rest.missing_policy === 'ZERO_POINTS' ? { ...rest, missing_justification: missing_justification?.trim() ?? '' } : rest,
  ),
})

export function rulesProblem(rules: Rules, facts: readonly FactSpec[]): Problem {
  const { gates, parameters } = settledRules(rules)
  if (parameters.length === 0) return 'Add at least one criterion that earns points.'
  try {
    readRubric(gates, parameters, facts)
    return null
  } catch (err) {
    if (!(err instanceof RubricProblem)) throw err
    const index = /^parameters\[(\d+)\]/.exec(err.at)?.[1]
    if (index === undefined) return err.at === 'parameters' ? err.message : `Who is eligible: ${err.message}`
    const wrong = parameters[Number(index)]
    if (err.at.endsWith('missing_justification')) return `${wrong.label}: say in at least 10 characters why a missing fact earns nothing.`
    return `${wrong.label.trim() || `Criterion ${Number(index) + 1}`}: ${err.message}`
  }
}

const REFERENCE = /^[A-Za-z0-9][A-Za-z0-9/_.-]{2,63}$/

export const assessmentProblem = (reference: string, isNeeded: boolean): Problem => {
  if (!reference.trim()) return isNeeded ? 'Give the reference of the data protection assessment.' : null
  return REFERENCE.test(reference.trim()) ? null : 'Write the assessment reference with 3 to 64 letters, digits, dots, dashes, underscores or slashes.'
}

export const amendmentProblem = (rules: Rules, facts: readonly FactSpec[], reference: string, justification: string): Problem =>
  firstProblem(rulesProblem(rules, facts), assessmentProblem(reference, true), longTextProblem(justification, 'the board’s reason'))

/** One line for each condition, with how deep it sits. */
export function gateLines(node: GateNode, nameOf: (condition: Condition) => string, depth = 0): { depth: number; text: string }[] {
  if ('args' in node) {
    const heading = { depth, text: node.op === 'and' ? 'All of these hold:' : 'At least one of these holds:' }
    return [heading, ...node.args.flatMap((arg) => gateLines(arg, nameOf, depth + 1))]
  }
  if ('arg' in node) return [{ depth, text: 'This does not hold:' }, ...gateLines(node.arg, nameOf, depth + 1)]
  return [{ depth, text: nameOf(node) }]
}

export function conditionName(condition: Condition, nameFact: (key: string) => string, nameValue: (key: string, value: Blank<FactValue>) => string): string {
  const start = `${nameFact(condition.fact)} ${conditionWords[condition.op]}`
  if ('values' in condition) return `${start}: ${condition.values.map((value) => nameValue(condition.fact, value)).join(', ')}`
  return 'value' in condition ? `${start} ${nameValue(condition.fact, condition.value)}` : start
}
