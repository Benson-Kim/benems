import type { ScoreVisibility, Shown } from './enums'
import type { CompareOp, ContestState, FactCategory, FactSpec, FactValue, GateOutcome, MissingPolicy, StateOp } from './rubricTypes'
import { countyName } from '@/lib/counties'

const tones = {
  neutral: 'bg-surface-muted text-ink-soft',
  waiting: 'bg-warning/10 text-warning',
  good: 'bg-success/10 text-success',
  bad: 'bg-danger/10 text-danger',
} as const

export const gateOutcomes: Record<GateOutcome, Shown> = {
  ELIGIBLE: { label: 'Eligible', tone: tones.good },
  INELIGIBLE: { label: 'Not eligible', tone: tones.bad },
  NEEDS_VERIFICATION: { label: 'Needs checking', tone: tones.waiting },
}

export const missingPolicies: Record<MissingPolicy, { label: string; means: string }> = {
  REQUIRE_VERIFICATION: { label: 'Ask staff to check first', means: 'The result waits until the fact is known.' },
  PROPORTIONAL_RENORMALIZE: { label: 'Share its weight among the rest', means: 'The applicant is scored on the other criteria only.' },
  ZERO_POINTS: { label: 'Give no points', means: 'A missing fact counts against the applicant, so say why that is fair.' },
}

export const scoreVisibilities: Record<ScoreVisibility, { label: string; means: string }> = {
  blind_until_recommendation_submitted: {
    label: 'After they recommend',
    means: 'A reviewer sees a score only once they have recorded their own recommendation. Anyone who can already read scores cannot be asked to review.',
  },
  coordinator_triage_only: { label: 'Coordinators only', means: 'Reviewers and approvers never see scores, and only people whose sole role is reviewing can be asked to review.' },
  visible_to_assigned_reviewers: { label: 'From the start', means: 'An assigned reviewer sees the score before they recommend.' },
}

export const categories: Record<FactCategory, string> = {
  STUDY_STAGE: 'Study stage',
  RECORD_STATUS: 'Record status',
  AGE: 'Age',
  LOCATION: 'Home county',
  SCHOOL: 'School',
  ACADEMIC_RESULTS: 'Academic results',
  ATTENDANCE: 'Attendance',
  EARLIER_AWARDS: 'Earlier awards',
  DOCUMENTS: 'Documents',
  FINANCIAL_NEED: 'Financial need',
  ADMISSION: 'Admission',
  COMMUNITY_SERVICE: 'Community service',
  HOUSEHOLD: 'Household',
  STUDY_PLAN: 'Study plan',
}

export const conditionWords: Record<CompareOp | StateOp | 'in', string> = {
  eq: 'is',
  neq: 'is not',
  in: 'is one of',
  gt: 'is more than',
  gte: 'is at least',
  lt: 'is less than',
  lte: 'is at most',
  exists: 'is known',
  is_verified: 'has been verified',
}

export const factName = (spec: FactSpec) => (spec.source === 'SELF_REPORTED' ? `${spec.label} (said by the applicant)` : spec.label)

export function valueName(spec: FactSpec | undefined, value: FactValue | null): string {
  if (value === null) return 'nothing yet'
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (spec?.key === 'beneficiary.county_code') return countyName(String(value))
  return String(value).replaceAll('_', ' ')
}

/** `beneficiary.status:NOT_MET` reads as "Record status: not met". */
export function reasonName(code: string, facts: readonly FactSpec[]): string {
  const [key, why] = code.split(':')
  const label = facts.find((spec) => spec.key === key)?.label ?? key
  return `${label}: ${why === 'MISSING' ? 'not known yet' : 'not met'}`
}

/** Basis points as a percentage, exactly: 8,250 is "82.5%". */
export function percent(bps: number): string {
  const whole = Math.trunc(bps / 100)
  const rest = String(bps % 100).padStart(2, '0').replace(/0+$/, '')
  return `${whole}${rest ? `.${rest}` : ''}%`
}

export const contestStates: Record<ContestState, Shown> = {
  open: { label: 'Waiting for an answer', tone: tones.waiting },
  upheld: { label: 'Result kept', tone: tones.neutral },
  reassessed: { label: 'Judged again', tone: tones.good },
}

/** A result as its applicant reads it. */
export const ownOutcomes: Record<GateOutcome, Shown & { means: string }> = {
  ELIGIBLE: { label: 'You meet the conditions', tone: tones.good, means: 'Your application goes on to be reviewed.' },
  INELIGIBLE: { label: 'Conditions not met', tone: tones.bad, means: 'What we have recorded does not meet the conditions of this cycle.' },
  NEEDS_VERIFICATION: { label: 'We need to check something', tone: tones.waiting, means: 'We are missing something we need, so the result is not final.' },
}
