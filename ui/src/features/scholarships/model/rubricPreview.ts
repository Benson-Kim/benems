import type { FactSpec, FactValue, GateOutcome, MissingPolicy, ParameterScore } from './rubricTypes'
import { factLabel, fromHundredths, isHundredths, numberOf } from './rubricWords'

// The server's arithmetic, repeated so that staff see what rules do while they write them. Only the server's own
// results count. Both copies are held to spec/test-vectors/scholarship-rubric-v1.json, and points are whole
// numbers throughout, because a rounded fraction could differ between the two.

const FULL = 10_000n
export const FULL_BPS = 10_000
export const MAX_DEPTH = 6
export const MAX_NODES = 64
export const MAX_PARAMETERS = 20
export const MAX_STEPS = 32
export const MAX_LABEL = 80
export const MAX_JUSTIFICATION = 500
const MIN_JUSTIFICATION = 10

type Raw = Record<string, unknown>

/** Why rules cannot be used, and which part of them is at fault, such as `parameters[1].scorer`. */
export class RubricProblem extends Error {
  readonly code: 'invalid_rubric' | 'unknown_fact'
  readonly at: string
  constructor(message: string, at: string, code: 'invalid_rubric' | 'unknown_fact' = 'invalid_rubric') {
    super(message)
    this.code = code
    this.at = at
  }
}

// --- Reading rules

const isObject = (raw: unknown): raw is Raw => typeof raw === 'object' && raw !== null && !Array.isArray(raw)

function objectOf(raw: unknown, at: string, required: readonly string[], optional: readonly string[] = []): Raw {
  if (!isObject(raw)) throw new RubricProblem('Expected an object.', at)
  const names = Object.keys(raw)
  if (!required.every((name) => names.includes(name)) || !names.every((name) => required.includes(name) || optional.includes(name))) {
    throw new RubricProblem(`Give exactly these fields: ${required.toSorted().join(', ')}.`, at)
  }
  return raw
}

function listOf(raw: unknown, at: string, least: number, most: number): unknown[] {
  if (!Array.isArray(raw) || raw.length < least || raw.length > most) throw new RubricProblem(`List ${least} to ${most} items.`, at)
  return raw
}

function wholeOf(raw: unknown, at: string, least: number, most: number, asked = `a whole number from ${least} to ${most}`): bigint {
  if (typeof raw !== 'number' || !Number.isInteger(raw) || raw < least || raw > most) throw new RubricProblem(`Give ${asked}.`, at)
  return BigInt(raw)
}

const upToTwoDecimals = (what: string, least: number, most: number) => `${what} from ${fromHundredths(least)} to ${fromHundredths(most)}, with at most two decimals`

function textOf(raw: unknown, at: string, least: number, most: number): string {
  const text = typeof raw === 'string' ? raw.trim() : ''
  const length = [...text].length
  if (length < least || length > most) throw new RubricProblem(`Give ${least} to ${most} characters.`, at)
  return text
}

const percentOf = (raw: unknown, at: string, least: number) => wholeOf(raw, at, least, FULL_BPS, upToTwoDecimals('a percentage', least, FULL_BPS))
const pointsOf = (raw: unknown, at: string) => percentOf(raw, at, 0)
const startOf = (raw: unknown, at: string, spec: FactSpec) =>
  wholeOf(raw, at, spec.minimum, spec.maximum, isHundredths(spec) ? upToTwoDecimals('a number', spec.minimum, spec.maximum) : undefined)

function memberOf<T extends string>(choices: readonly T[], raw: unknown, at: string): T {
  const found = choices.find((choice) => choice === raw)
  if (found === undefined) throw new RubricProblem(`Choose one of: ${choices.join(', ')}.`, at)
  return found
}

function idOf(raw: unknown, at: string): string {
  if (typeof raw !== 'string' || !/^[a-z][a-z0-9_]{0,31}$/.test(raw)) {
    throw new RubricProblem('A parameter id starts with a letter and has lower-case letters, digits and underscores, 32 at most.', at)
  }
  return raw
}

export function accepts(spec: FactSpec, value: unknown): value is FactValue {
  if (spec.type === 'boolean') return typeof value === 'boolean'
  if (spec.type === 'integer') return typeof value === 'number' && Number.isInteger(value) && value >= spec.minimum && value <= spec.maximum
  return typeof value === 'string' && spec.allowed.includes(value)
}

function valueOf(spec: FactSpec, raw: unknown, at: string): FactValue {
  if (!accepts(spec, raw)) throw new RubricProblem(`${factLabel(spec)}: this value is not one the catalog allows.`, at)
  return raw
}

export interface KnownFact {
  value: FactValue
  verified: boolean
}
/** A fact nobody knows has no entry at all. */
export type KnownFacts = ReadonlyMap<string, KnownFact>

// --- The gate

const OPS = ['and', 'or', 'not', 'eq', 'neq', 'in', 'gt', 'gte', 'lt', 'lte', 'exists', 'is_verified'] as const
type Op = (typeof OPS)[number]
const ORDERED: readonly Op[] = ['gt', 'gte', 'lt', 'lte']

/** `holds` is null when it cannot be known yet. `because` names the facts that keep it from holding. */
interface Verdict {
  holds: boolean | null
  because: string[]
}
type Judge = (facts: KnownFacts) => Verdict

function compares(op: Op, actual: FactValue, values: readonly FactValue[]): boolean {
  const [wanted] = values
  switch (op) {
    case 'neq':
      return actual !== wanted
    case 'gt':
      return actual > wanted
    case 'gte':
      return actual >= wanted
    case 'lt':
      return actual < wanted
    case 'lte':
      return actual <= wanted
    default:
      return values.includes(actual)
  }
}

const leaf =
  (op: Op, spec: FactSpec, values: readonly FactValue[] = []): Judge =>
  (facts) => {
    const fact = facts.get(spec.key)
    const because = [`${spec.key}:${fact ? 'NOT_MET' : 'MISSING'}`]
    if (op === 'exists') return { holds: fact !== undefined, because }
    if (op === 'is_verified') return { holds: fact?.verified === true, because }
    return { holds: fact ? compares(op, fact.value, values) : null, because }
  }

const negated =
  (inner: Judge): Judge =>
  (facts) => {
    const { holds, because } = inner(facts)
    return { holds: holds === null ? null : !holds, because }
  }

const joined =
  (op: 'and' | 'or', parts: readonly Judge[]): Judge =>
  (facts) => {
    const verdicts = parts.map((part) => part(facts))
    const settles = op === 'or'
    let holds: boolean | null = !settles
    if (verdicts.some((verdict) => verdict.holds === settles)) holds = settles
    else if (verdicts.some((verdict) => verdict.holds === null)) holds = null
    // Only the parts that share the outcome explain it.
    return { holds, because: verdicts.filter((verdict) => verdict.holds === holds).flatMap((verdict) => verdict.because) }
  }

// --- Scorers

type Score = (value: FactValue) => bigint

function steps(raw: unknown, spec: FactSpec, at: string, name: 'from' | 'x', least: number) {
  const read = listOf(raw, at, least, MAX_STEPS).map((item) => {
    const step = objectOf(item, at, [name, 'points_bps'])
    return { start: startOf(step[name], at, spec), points: step.points_bps }
  })
  if (read.some((step, index) => index > 0 && step.start <= read[index - 1].start)) {
    throw new RubricProblem('List the steps from the smallest value to the largest, each once.', at)
  }
  return read.map((step) => ({ start: step.start, points: pointsOf(step.points, at) }))
}

const SCORERS = ['band_table', 'piecewise_linear_int', 'enum_points', 'boolean_points'] as const
const FITS = { band_table: 'integer', piecewise_linear_int: 'integer', enum_points: 'enum', boolean_points: 'boolean' } as const

function scorerOf(raw: unknown, spec: FactSpec, at: string): Score {
  const kind = memberOf(SCORERS, isObject(raw) ? raw.kind : null, at)
  if (spec.type !== FITS[kind]) throw new RubricProblem(`${factLabel(spec)} cannot be scored this way.`, at)
  if (kind === 'band_table') {
    const bands = steps(objectOf(raw, at, ['kind', 'bands']).bands, spec, at, 'from', 1)
    if (bands[0].start !== BigInt(spec.minimum)) throw new RubricProblem(`The first band starts at ${numberOf(spec, spec.minimum)}.`, at)
    return (value) => bands.findLast((band) => band.start <= BigInt(value))?.points ?? 0n
  }
  if (kind === 'piecewise_linear_int') {
    const line = steps(objectOf(raw, at, ['kind', 'points']).points, spec, at, 'x', 2)
    return (value) => {
      const x = BigInt(value)
      const next = line.findIndex((point) => x <= point.start)
      if (next === 0) return line[0].points
      if (next < 0) return line[line.length - 1].points
      const [start, end] = [line[next - 1], line[next]]
      // Rounds towards the start of the segment, whichever way it slopes.
      const step = (gap: bigint) => (gap * (x - start.start)) / (end.start - start.start)
      return end.points >= start.points ? start.points + step(end.points - start.points) : start.points - step(start.points - end.points)
    }
  }
  if (kind === 'enum_points') {
    const node = objectOf(raw, at, ['kind', 'points', 'otherwise_bps'])
    if (!isObject(node.points) || Object.keys(node.points).length === 0) throw new RubricProblem('Give points for at least one value.', at)
    const listed = new Map(Object.entries(node.points).map(([value, points]) => [valueOf(spec, value, at), pointsOf(points, at)]))
    const otherwise = pointsOf(node.otherwise_bps, at)
    return (value) => listed.get(value) ?? otherwise
  }
  const node = objectOf(raw, at, ['kind', 'true_bps', 'false_bps'])
  const [whenTrue, whenFalse] = [pointsOf(node.true_bps, at), pointsOf(node.false_bps, at)]
  return (value) => (value === true ? whenTrue : whenFalse)
}

// --- Parameters and the whole rubric

interface ReadParameter {
  id: string
  key: string
  weight: bigint
  policy: MissingPolicy
  score: Score
}

const byText = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0)

/**
 * Scales positive weights so they make exactly 10,000, giving the points lost to rounding one each to the largest
 * remainders. Equal remainders go to the smaller id first.
 */
export function shareOut(weights: ReadonlyMap<string, bigint>): Map<string, bigint> {
  const whole = [...weights.values()].reduce((sum, weight) => sum + weight, 0n)
  if (whole <= 0n) return new Map()
  const shares = new Map([...weights].map(([id, weight]) => [id, (weight * FULL) / whole]))
  const left = FULL - [...shares.values()].reduce((sum, share) => sum + share, 0n)
  const byRemainder = [...weights]
    .map(([id, weight]) => ({ id, rest: (weight * FULL) % whole }))
    .sort((a, b) => (a.rest === b.rest ? byText(a.id, b.id) : a.rest > b.rest ? -1 : 1))
  for (const { id } of byRemainder.slice(0, Number(left))) shares.set(id, (shares.get(id) ?? 0n) + 1n)
  return shares
}

export interface Evaluation {
  outcome: GateOutcome
  reason_codes: string[]
  total_score_bps: number
  verified_parameter_count: number
  parameter_scores: ParameterScore[]
}

export interface Rubric {
  evaluate: (facts: KnownFacts) => Evaluation
}

const POLICIES = ['REQUIRE_VERIFICATION', 'PROPORTIONAL_RENORMALIZE', 'ZERO_POINTS'] as const

/** Ways to treat a missing fact. An applicant chooses what to leave blank in a survey, so that may never pay. */
export const policiesFor = (spec: FactSpec): readonly MissingPolicy[] =>
  spec.source === 'SELF_REPORTED' ? POLICIES.filter((policy) => policy !== 'PROPORTIONAL_RENORMALIZE') : POLICIES

/** Checks rules as the server does, and throws a RubricProblem for the first fault. */
export function readRubric(gates: unknown, parameters: unknown, catalog: readonly FactSpec[]): Rubric {
  const specs = new Map(catalog.map((spec) => [spec.key, spec]))
  const specOf = (key: unknown, at: string): FactSpec => {
    const spec = typeof key === 'string' ? specs.get(key) : undefined
    if (!spec) throw new RubricProblem('Rules may use only the facts in the catalog.', at, 'unknown_fact')
    return spec
  }

  const parameterOf = (raw: unknown, at: string): ReadParameter => {
    const node = objectOf(raw, at, ['param_id', 'label', 'fact', 'weight_bps', 'missing_policy', 'scorer'], ['missing_justification'])
    const spec = specOf(node.fact, at)
    const policy = memberOf(POLICIES, node.missing_policy, at)
    if (!policiesFor(spec).includes(policy)) {
      throw new RubricProblem('Leaving a survey question blank would raise the score. Choose another way.', at)
    }
    if (policy === 'ZERO_POINTS') textOf(node.missing_justification, `${at}.missing_justification`, MIN_JUSTIFICATION, MAX_JUSTIFICATION)
    else if ((node.missing_justification ?? '') !== '') {
      throw new RubricProblem('Only a parameter that gives no points for a missing fact needs a justification.', at)
    }
    const id = idOf(node.param_id, at)
    textOf(node.label, at, 1, MAX_LABEL)
    return { id, key: spec.key, weight: percentOf(node.weight_bps, at, 1), policy, score: scorerOf(node.scorer, spec, `${at}.scorer`) }
  }

  let nodes = 0
  const gateOf = (raw: unknown, at: string, depth = 1): Judge => {
    nodes += 1
    if (depth > MAX_DEPTH) throw new RubricProblem(`Nest conditions at most ${MAX_DEPTH} deep.`, at)
    if (nodes > MAX_NODES) throw new RubricProblem(`Use at most ${MAX_NODES} conditions.`, at)
    const op = memberOf(OPS, isObject(raw) ? raw.op : null, at)
    if (op === 'and' || op === 'or') {
      const args = listOf(objectOf(raw, at, ['op', 'args']).args, at, 1, MAX_NODES)
      return joined(op, args.map((arg, index) => gateOf(arg, `${at}.args[${index}]`, depth + 1)))
    }
    if (op === 'not') return negated(gateOf(objectOf(raw, at, ['op', 'arg']).arg, `${at}.arg`, depth + 1))
    if (op === 'exists' || op === 'is_verified') return leaf(op, specOf(objectOf(raw, at, ['op', 'fact']).fact, at))
    if (op === 'in') {
      const node = objectOf(raw, at, ['op', 'fact', 'values'])
      const spec = specOf(node.fact, at)
      const listed = listOf(node.values, at, 1, MAX_NODES).map((value) => valueOf(spec, value, at))
      if (new Set(listed).size !== listed.length) throw new RubricProblem('List each value once.', at)
      return leaf(op, spec, listed)
    }
    const node = objectOf(raw, at, ['op', 'fact', 'value'])
    const spec = specOf(node.fact, at)
    if (ORDERED.includes(op) && spec.type !== 'integer') throw new RubricProblem(`${factLabel(spec)} has no order to compare by.`, at)
    return leaf(op, spec, [valueOf(spec, node.value, at)])
  }

  const read = listOf(parameters, 'parameters', 1, MAX_PARAMETERS).map((raw, index) => parameterOf(raw, `parameters[${index}]`))
  const repeated = read.findIndex((one, index) => read.findIndex((other) => other.id === one.id) < index)
  if (repeated >= 0) throw new RubricProblem('Use each parameter id once.', `parameters[${repeated}]`)
  if (read.reduce((sum, one) => sum + one.weight, 0n) !== FULL) {
    throw new RubricProblem('The weights must add up to exactly 100%.', 'parameters')
  }
  const gate = gateOf(gates, 'gates')

  return {
    evaluate(facts) {
      const weights = shareOut(
        new Map(read.filter((one) => facts.has(one.key) || one.policy !== 'PROPORTIONAL_RENORMALIZE').map((one) => [one.id, one.weight])),
      )
      let earned = 0n
      const parameter_scores = read.map((one): ParameterScore => {
        const fact = facts.get(one.key)
        const weight = weights.get(one.id) ?? 0n
        const points = fact ? one.score(fact.value) : 0n
        earned += points * weight
        return {
          param_id: one.id,
          points_bps: Number(points),
          weight_bps: Number(weight),
          missing_policy_applied: fact ? null : one.policy,
          reason_code: fact ? 'SCORED' : 'MISSING',
        }
      })
      const verdict = gate(facts)
      const unknown = read
        .filter((one) => !facts.has(one.key) && (one.policy === 'REQUIRE_VERIFICATION' || weights.size === 0))
        .map((one) => `${one.key}:MISSING`)
      const codes = verdict.holds === true ? [] : verdict.because
      let outcome: GateOutcome = 'ELIGIBLE'
      if (verdict.holds === false) outcome = 'INELIGIBLE'
      else if (verdict.holds === null || unknown.length > 0) {
        outcome = 'NEEDS_VERIFICATION'
        codes.push(...unknown)
      }
      return {
        outcome,
        reason_codes: [...new Set(codes)].sort(byText),
        total_score_bps: Number(earned / FULL),
        verified_parameter_count: read.filter((one) => facts.get(one.key)?.verified === true).length,
        parameter_scores,
      }
    },
  }
}

// --- Ranking

export interface Standing {
  application_id: string
  total_score_bps: number
  verified_parameter_count: number
  submitted_at: string
}

export const inRankOrder = <T extends Standing>(standings: readonly T[]): T[] =>
  standings.toSorted(
    (a, b) =>
      b.total_score_bps - a.total_score_bps ||
      b.verified_parameter_count - a.verified_parameter_count ||
      Date.parse(a.submitted_at) - Date.parse(b.submitted_at) ||
      byText(a.application_id, b.application_id),
  )
