import type { AmendmentItem, ContestItem, CycleRubrics, RubricItem, ShortlistItem, ShortlistPage } from './api/rubricsApi'
import type { EligibilitySummary, ScholarshipCycle } from './api/types'
import type { FactSpec, Parameter, Rules } from './model/rubricTypes'

// Invented records for tests. Every person here is made up.

const AT = '2026-03-02T08:00:00Z'
const spec = { source: 'VERIFIED', allowed: [], minimum: 0, maximum: 0, is_attestable: false } as const

export const someFacts: FactSpec[] = [
  { ...spec, key: 'beneficiary.status', label: 'Record status', type: 'enum', category: 'RECORD_STATUS', allowed: ['Active', 'On Hold', 'Inactive'] },
  { ...spec, allowed: [], key: 'beneficiary.is_minor', label: 'Under eighteen', type: 'boolean', category: 'AGE' },
  { ...spec, allowed: [], key: 'documents.required_count_verified', label: 'Required documents verified', type: 'integer', category: 'DOCUMENTS', maximum: 20 },
]

export const aParameter = (change: Partial<Parameter> = {}): Parameter => ({
  param_id: 'documents',
  label: 'Complete papers',
  fact: 'documents.required_count_verified',
  weight_bps: 10_000,
  missing_policy: 'REQUIRE_VERIFICATION',
  scorer: { kind: 'band_table', bands: [{ from: 0, points_bps: 0 }, { from: 3, points_bps: 10_000 }] },
  ...change,
})

export const someRules = (change: Partial<Rules> = {}): Rules => ({
  gates: { op: 'and', args: [{ op: 'eq', fact: 'beneficiary.status', value: 'Active' }] },
  parameters: [aParameter()],
  ...change,
})

export const aCycle = (change: Partial<ScholarshipCycle> = {}): ScholarshipCycle => ({
  id: 'cycle-1',
  label: 'PSS 2026',
  state: 'DRAFT',
  opens_on: null,
  closes_on: null,
  min_required_reviews: 1,
  required_checklist_keys: [],
  owner_committee_id: null,
  score_visibility_policy: 'blind_until_recommendation_submitted',
  active_rubric_version_id: null,
  opened_at: null,
  version: 3,
  created_at: AT,
  updated_at: AT,
  ...change,
})

export const aRubric = (change: Partial<RubricItem> = {}): RubricItem => ({
  id: 'rubric-1',
  cycle_id: 'cycle-1',
  version_number: 1,
  status: 'draft',
  rules_sha256: 'a'.repeat(64),
  version: 2,
  ...someRules(),
  dpia_reference_code: 'DPIA-2026-01',
  is_mine: false,
  can_open: true,
  created_at: AT,
  updated_at: AT,
  frozen_at: null,
  ...change,
})

export const theRubrics = (items: RubricItem[], change: Partial<CycleRubrics> = {}): CycleRubrics => ({ items, facts: someFacts, can_manage: true, has_conflict: false, ...change })

export const anAmendment = (change: Partial<AmendmentItem> = {}): AmendmentItem => ({
  id: 'amendment-1',
  cycle_id: 'cycle-1',
  state: 'proposed',
  version: 1,
  base_version_number: 1,
  ...someRules(),
  board_justification: 'The board widened the scheme.',
  dpia_reference_code: 'DPIA-2026-02',
  impact: { evaluated: 12, newly_eligible: null, no_longer_eligible: 0, score_raised: 6, score_lowered: null },
  proposed_by_name: 'Neema Test',
  proposed_at: AT,
  approved_by_name: '',
  approved_at: null,
  can_approve: true,
  ...change,
})

export const aStanding = (change: Partial<ShortlistItem> = {}): ShortlistItem => ({
  application_id: 'application-1',
  reference_code: 'PSS-2026-TEST0001',
  graduate_name: 'Amani Test',
  outcome: 'ELIGIBLE',
  details_removed: false,
  reason_codes: [],
  total_score_bps: 8250,
  verified_parameter_count: 1,
  parameter_scores: [{ param_id: 'documents', points_bps: 8250, weight_bps: 10_000, missing_policy_applied: null, reason_code: 'SCORED' }],
  rank: 1,
  submitted_at: AT,
  evaluated_at: AT,
  ...change,
})

export const aShortlist = (change: Partial<ShortlistPage> = {}): ShortlistPage => ({
  items: [aStanding()],
  next_offset: null,
  ranks_shown: true,
  score_visibility_policy: 'blind_until_recommendation_submitted',
  awaiting_my_review: 0,
  ...change,
})

export const aContest = (change: Partial<ContestItem> = {}): ContestItem => ({
  id: 'contest-1',
  application_id: 'application-1',
  reference_code: 'PSS-2026-TEST0001',
  cycle_label: 'PSS 2026',
  graduate_name: 'Amani Test',
  state: 'open',
  outcome: 'INELIGIBLE',
  details_removed: false,
  reasons: ['RECORD_STATUS'],
  statement: 'My record is out of date.',
  resolution_note: '',
  submitted_at: AT,
  due_on: '2026-04-01',
  adjudicated_at: null,
  version: 1,
  ...change,
})

export const aResult = (change: Partial<EligibilitySummary> = {}): EligibilitySummary => ({
  evaluation_id: 'evaluation-1',
  outcome: 'INELIGIBLE',
  details_removed: false,
  reasons: ['RECORD_STATUS'],
  criteria: [{ category: 'DOCUMENTS', weight_bps: 10_000 }],
  evaluated_at: AT,
  can_contest: true,
  contest: null,
  ...change,
})
