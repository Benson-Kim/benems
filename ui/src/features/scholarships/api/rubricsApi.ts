import { apiBaseUrl } from '@/lib/apiMode'
import type { FactCategory, FactSpec, GateOutcome, ParameterScore, Rules, ContestState } from '../model/rubricTypes'
import type { ScoreVisibility } from '../model/enums'
import { createTransport, segment, withQuery } from './transport'
import type { ChangeOptions, CursorPage, CycleReceipt, WriteOptions } from './types'

const PAGE_SIZE = 50

export interface RubricReceipt {
  id: string
  cycle_id: string
  version_number: number
  status: 'draft' | 'frozen' | 'superseded'
  rules_sha256: string
  version: number
}

export interface RubricItem extends RubricReceipt, Rules {
  dpia_reference_code: string
  /** The caller wrote some of these rules, so somebody else has to open the cycle with them. */
  is_mine: boolean
  can_open: boolean
  created_at: string
  updated_at: string
  frozen_at: string | null
}

export interface CycleRubrics {
  /** Newest first. */
  items: RubricItem[]
  facts: FactSpec[]
  can_manage: boolean
  has_conflict: boolean
}

export const SCHOOL_BANDS = ['NATIONAL', 'COUNTY', 'SUB_COUNTY', 'OTHER'] as const
export type SchoolBand = (typeof SCHOOL_BANDS)[number]

/** Null stands for a count that would tell about a few people. */
export type Count = number | null

export interface PreviewBand {
  band: SchoolBand
  people: Count
  eligible: Count
  needs_verification: Count
  ineligible: Count
  /** People in each fifth of the scale, lowest first. */
  scores: Count[]
}

export interface RubricPreview {
  cohort: 'APPLICANTS' | 'GRADUATES'
  people: Count
  bands: PreviewBand[]
  is_partial: boolean
}

export interface AmendmentReceipt {
  id: string
  cycle_id: string
  state: 'proposed' | 'approved'
  version: number
}

export interface AmendmentItem extends AmendmentReceipt, Rules {
  base_version_number: number
  board_justification: string
  dpia_reference_code: string
  impact: { evaluated: Count; newly_eligible: Count; no_longer_eligible: Count; score_raised: Count; score_lowered: Count }
  proposed_by_name: string
  proposed_at: string
  approved_by_name: string
  approved_at: string | null
  can_approve: boolean
}

export interface CycleAmendments {
  items: AmendmentItem[]
  can_manage: boolean
  has_conflict: boolean
}

export interface AmendmentInput extends Rules {
  board_justification: string
  dpia_reference_code: string
}

export interface ShortlistItem {
  application_id: string
  reference_code: string
  graduate_name: string
  outcome: GateOutcome
  /** The applicant was erased, and with them the reasons and the points for each criterion. */
  details_removed: boolean
  reason_codes: string[]
  total_score_bps: number
  verified_parameter_count: number
  parameter_scores: ParameterScore[]
  rank: number | null
  submitted_at: string
  evaluated_at: string
}

export interface ShortlistPage {
  items: ShortlistItem[]
  next_offset: number | null
  ranks_shown: boolean
  score_visibility_policy: ScoreVisibility
  awaiting_my_review: number
}

export interface ContestItem {
  id: string
  application_id: string
  reference_code: string
  cycle_label: string
  graduate_name: string
  state: ContestState
  outcome: GateOutcome
  /** The applicant was erased, and with them what they asked about. */
  details_removed: boolean
  reasons: FactCategory[]
  statement: string
  resolution_note: string
  submitted_at: string
  due_on: string
  adjudicated_at: string | null
  version: number
}

export interface ContestAnswer {
  outcome: Exclude<ContestState, 'open'>
  note: string
}

export function createRubricsApi(baseUrl: string) {
  const { read, ask, create, change } = createTransport(baseUrl)
  const cycle = (id: string) => `/scholarship-cycles/${segment(id)}`
  return {
    listRubrics: (cycleId: string, signal?: AbortSignal) => read<CycleRubrics>(`${cycle(cycleId)}/rubrics`, signal),
    createDraft: (cycleId: string, input: Rules & { dpia_reference_code?: string }, options: WriteOptions) =>
      create<RubricReceipt>(`${cycle(cycleId)}/rubrics`, input, options),
    saveDraft: (cycleId: string, input: Rules & { dpia_reference_code?: string }, options: ChangeOptions) =>
      change<RubricReceipt>('PATCH', `${cycle(cycleId)}/rubrics`, input, options),
    preview: (cycleId: string, rules: Rules) => ask<RubricPreview>(`${cycle(cycleId)}/rubric-preview`, rules),
    open: (cycleId: string, input: { rubric_id: string; rubric_version: number }, options: ChangeOptions) =>
      change<CycleReceipt>('POST', `${cycle(cycleId)}/open`, input, options),
    listAmendments: (cycleId: string, signal?: AbortSignal) => read<CycleAmendments>(`${cycle(cycleId)}/rubric-amendments`, signal),
    propose: (cycleId: string, input: AmendmentInput, options: ChangeOptions) =>
      change<AmendmentReceipt>('POST', `${cycle(cycleId)}/rubric-amendments`, input, options),
    approve: (cycleId: string, amendmentId: string, options: ChangeOptions) =>
      change<AmendmentReceipt>('POST', `${cycle(cycleId)}/rubric-amendments/${segment(amendmentId)}/approve`, {}, options),
    shortlist: (cycleId: string, offset: number, signal?: AbortSignal) =>
      read<ShortlistPage>(withQuery(`${cycle(cycleId)}/shortlist`, { offset, limit: PAGE_SIZE }), signal),
    listContests: (cursor: string | null, signal?: AbortSignal) =>
      read<CursorPage<ContestItem>>(withQuery('/scholarship-contests', { limit: PAGE_SIZE, cursor }), signal),
    answerContest: (id: string, input: ContestAnswer, options: ChangeOptions) =>
      change<{ id: string; version: number }>('POST', `/scholarship-contests/${segment(id)}/answer`, input, options),
  }
}

export const rubricsApi = createRubricsApi(apiBaseUrl)
