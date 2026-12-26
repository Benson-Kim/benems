export const GATE_OUTCOMES = ['ELIGIBLE', 'INELIGIBLE', 'NEEDS_VERIFICATION'] as const
export type GateOutcome = (typeof GATE_OUTCOMES)[number]

export const MISSING_POLICIES = ['REQUIRE_VERIFICATION', 'PROPORTIONAL_RENORMALIZE', 'ZERO_POINTS'] as const
export type MissingPolicy = (typeof MISSING_POLICIES)[number]

export const CONTEST_STATES = ['open', 'upheld', 'reassessed'] as const
export type ContestState = (typeof CONTEST_STATES)[number]

export type ScoreReason = 'SCORED' | 'MISSING'
export type FactType = 'enum' | 'integer' | 'boolean'
export type FactValue = boolean | number | string

export const FACT_CATEGORIES = [
  'STUDY_STAGE',
  'RECORD_STATUS',
  'AGE',
  'LOCATION',
  'SCHOOL',
  'ACADEMIC_RESULTS',
  'ATTENDANCE',
  'EARLIER_AWARDS',
  'DOCUMENTS',
  'FINANCIAL_NEED',
  'ADMISSION',
  'COMMUNITY_SERVICE',
  'HOUSEHOLD',
  'STUDY_PLAN',
] as const
export type FactCategory = (typeof FACT_CATEGORIES)[number]

/** One fact a rule may ask about, as the server lists it. */
export interface FactSpec {
  key: string
  label: string
  type: FactType
  category: FactCategory
  source: 'VERIFIED' | 'SELF_REPORTED'
  allowed: string[]
  minimum: number
  maximum: number
  is_attestable: boolean
}

export interface ParameterScore {
  param_id: string
  points_bps: number
  weight_bps: number
  missing_policy_applied: MissingPolicy | null
  reason_code: ScoreReason
}

/** A field somebody is still filling in is null, which no check accepts. */
export type Blank<T> = T | null

export type GroupOp = 'and' | 'or'
export type CompareOp = 'eq' | 'neq' | 'gt' | 'gte' | 'lt' | 'lte'
export type StateOp = 'exists' | 'is_verified'

export type GateNode =
  | { op: GroupOp; args: GateNode[] }
  | { op: 'not'; arg: GateNode }
  | { op: CompareOp; fact: string; value: Blank<FactValue> }
  | { op: 'in'; fact: string; values: Blank<FactValue>[] }
  | { op: StateOp; fact: string }

export type Scorer =
  | { kind: 'band_table'; bands: { from: Blank<number>; points_bps: Blank<number> }[] }
  | { kind: 'piecewise_linear_int'; points: { x: Blank<number>; points_bps: Blank<number> }[] }
  | { kind: 'enum_points'; points: Record<string, Blank<number>>; otherwise_bps: Blank<number> }
  | { kind: 'boolean_points'; true_bps: Blank<number>; false_bps: Blank<number> }

export interface Parameter {
  param_id: string
  label: string
  fact: string
  weight_bps: Blank<number>
  missing_policy: MissingPolicy
  missing_justification?: string
  scorer: Scorer
}

export interface Rules {
  gates: GateNode
  parameters: Parameter[]
}
