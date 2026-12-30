import type { Currency } from '@/lib/money'
import type { ChangeOptions, CursorPage, WriteOptions } from '@/lib/records/types'
import type {
  BudgetStatus,
  EncumbranceSource,
  HierarchyLevel,
  LineFigures,
  OverrideStatus,
  PoolRestriction,
  VirementStatus,
  VirementTier,
} from '../model/budgetGovernance'
import type { BudgetCategory } from '../model/enums'
import type { PersonRef, Ref } from './types'

export interface CommitteeBudgetSummary extends Ref {
  workspace_id: string
  committee_name: string
  /** Another committee showed it, so only its figures are there. */
  is_shared: boolean
  hierarchy_level: HierarchyLevel
  subject_id: string | null
  subject_name: string
  title: string
  currency: Currency
  starts_on: string
  ends_on: string
  status: BudgetStatus
  totals: Pick<LineFigures, 'approved_minor' | 'variance_override_minor' | 'encumbered_minor' | 'disbursed_minor'>
  created_at: string
  updated_at: string
}

export interface GovernanceLine extends Ref, LineFigures {
  position: number
  category: BudgetCategory
  description: string
  currency: Currency
  is_admin_overhead: boolean
}

export interface CommitteeBudget extends CommitteeBudgetSummary {
  minor_virement_max_minor: number
  parent_id: string | null
  parent_title: string | null
  prepared_by: PersonRef | null
  submitted_by: PersonRef | null
  submitted_at: string | null
  ratified_by: PersonRef | null
  ratified_at: string | null
  ratified_motion_id: string | null
  ratified_motion_title: string | null
  own_office: string | null
  lines: GovernanceLine[]
}

export interface BudgetTermsInput {
  title: string
  starts_on: string
  ends_on: string
  minor_virement_max_minor: number
  parent_id: string | null
  subject_id: string | null
}

export interface CommitteeBudgetInput extends BudgetTermsInput {
  workspace_id: string
  hierarchy_level: HierarchyLevel
  currency: Currency
}

export interface PlannedLineInput {
  category: BudgetCategory
  description: string
  amount_minor: number
  is_admin_overhead: boolean
}

export interface NamedChoice {
  id: string
  name: string
}

export interface UsablePool {
  id: string
  code: string
  name: string
  currency: Currency
  restriction: PoolRestriction
}

export interface UnusedMotion {
  id: string
  title: string
  adopted_at: string | null
}

export interface EventCeiling {
  id: string
  committee_name: string
  budget_title: string
  category: BudgetCategory
  description: string
  currency: Currency
  headroom_minor: number
}

export interface EncumbranceInput {
  fund_pool_id: string
  source_type: EncumbranceSource
  source_id: string | null
  description: string
  amount_minor: number
}

export interface Encumbrance extends Ref {
  budget_line_id: string
  fund_pool_id: string
  fund_pool_code: string
  fund_pool_name: string
  currency: Currency
  source_type: EncumbranceSource
  source_id: string
  description: string
  original_minor: number
  remaining_minor: number
  disbursed_minor: number
  released_minor: number
  created_by: PersonRef
  created_at: string
  updated_at: string
}

export interface AmountAndReason {
  amount_minor: number
  reason: string
}

export interface VarianceOverride extends Ref {
  budget_line_id: string
  amount_minor: number
  reason: string
  status: OverrideStatus
  requested_by: PersonRef
  requested_at: string
  approved_by: PersonRef | null
  approved_at: string | null
  ratified_motion_id: string | null
}

export interface VirementInput extends AmountAndReason {
  source_line_id: string
  target_line_id: string
}

export interface VirementSide {
  line_id: string
  category: BudgetCategory
  description: string
  budget_id: string
  budget_title: string
  workspace_id: string
  committee_name: string
}

export interface Virement extends Ref {
  source: VirementSide
  target: VirementSide
  currency: Currency
  amount_minor: number
  reason: string
  tier: VirementTier
  status: VirementStatus
  proposed_by: PersonRef
  proposed_at: string
  approved_by: PersonRef | null
  approved_at: string | null
  ratified_motion_id: string | null
  accepted_by: PersonRef | null
  accepted_at: string | null
  executed_at: string | null
}

export type BudgetStep = 'submit' | 'return'

export interface CommitteeBudgetsApi {
  listBudgets(workspaceId: string | null, cursor: string | null, signal?: AbortSignal): Promise<CursorPage<CommitteeBudgetSummary>>
  getBudget(id: string, signal?: AbortSignal): Promise<CommitteeBudget>
  createBudget(input: CommitteeBudgetInput, options: WriteOptions): Promise<CommitteeBudget>
  updateBudget(id: string, input: BudgetTermsInput, options: ChangeOptions): Promise<CommitteeBudget>
  replaceLines(id: string, lines: readonly PlannedLineInput[], options: ChangeOptions): Promise<CommitteeBudget>
  takeStep(id: string, step: BudgetStep, options: ChangeOptions): Promise<CommitteeBudget>
  ratify(id: string, motionId: string, options: ChangeOptions): Promise<CommitteeBudget>
  listSubjects(workspaceId: string, level: HierarchyLevel, search: string, signal?: AbortSignal): Promise<NamedChoice[]>
  listUsablePools(budgetId: string, signal?: AbortSignal): Promise<UsablePool[]>
  listUnusedMotions(workspaceId: string, signal?: AbortSignal): Promise<UnusedMotion[]>
  listEventCeilings(eventId: string, signal?: AbortSignal): Promise<EventCeiling[]>
  listEncumbrances(lineId: string, cursor: string | null, signal?: AbortSignal): Promise<CursorPage<Encumbrance>>
  encumber(lineId: string, input: EncumbranceInput, options: WriteOptions): Promise<Encumbrance>
  release(id: string, input: AmountAndReason, options: ChangeOptions): Promise<Encumbrance>
  listOverrides(lineId: string, cursor: string | null, signal?: AbortSignal): Promise<CursorPage<VarianceOverride>>
  requestOverride(lineId: string, input: AmountAndReason, options: WriteOptions): Promise<VarianceOverride>
  approveOverride(id: string, motionId: string | null, options: ChangeOptions): Promise<VarianceOverride>
  listVirements(budgetId: string, cursor: string | null, signal?: AbortSignal): Promise<CursorPage<Virement>>
  proposeVirement(input: VirementInput, options: WriteOptions): Promise<Virement>
  approveVirement(id: string, motionId: string | null, options: ChangeOptions): Promise<Virement>
}
