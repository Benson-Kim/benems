import type {
  ApplicationCommand,
  ApplicationSort,
  ApplicationState,
  AssignmentState,
  AwardAction,
  AwardCommand,
  AwardState,
  ChecklistStatus,
  Currency,
  CycleCommand,
  CycleState,
  HoldKind,
  Outcome,
  PortalAwardAction,
  PortalState,
  Recommendation,
  ReconsiderationAwardAction,
  RevisionKind,
  ScoreVisibility,
} from '../model/enums'
import type { ContestState, FactCategory, GateOutcome } from '../model/rubricTypes'

export interface CursorPage<T> {
  items: T[]
  next_cursor: string | null
}

// --- Cycles

export interface OpenCycle {
  id: string
  label: string
  opens_on: string | null
  closes_on: string | null
}

export interface ScholarshipCycle extends OpenCycle {
  state: CycleState
  min_required_reviews: number
  required_checklist_keys: string[]
  owner_committee_id: string | null
  score_visibility_policy: ScoreVisibility
  active_rubric_version_id: string | null
  opened_at: string | null
  version: number
  created_at: string
  updated_at: string
}

export interface CycleInput {
  label: string
  opens_on: string | null
  closes_on: string | null
  min_required_reviews: number
  required_checklist_keys: string[]
  score_visibility_policy: ScoreVisibility
}

export interface CycleReceipt {
  id: string
  state: CycleState
  version: number
}

export interface ScholarshipSummary {
  decisions_enabled: boolean
  as_of: string
  open_cycle: OpenCycle | null
  in_review: number
  decision_ready: number
  active_holders: number
  active_incomplete_dates: number
  workload: { reviewer_id: string; reviewer_name: string; open_assignments: number }[]
}

// --- Applications

export interface ApplicationQuery {
  search: string
  cycleId: string
  state: ApplicationState | ''
  sort: ApplicationSort
}

export interface ApplicationItem {
  id: string
  reference_code: string
  cycle_id: string
  cycle_label: string
  graduate_id: string
  graduate_name: string
  course_label: string
  state: ApplicationState
  received_on: string | null
  is_assigned_to_me: boolean
  version: number
  created_at: string
  updated_at: string
}

export interface ChecklistItem {
  item_key: string
  is_required: boolean
  status: ChecklistStatus
  evidence_ref: string
  verified_by_name: string
  verified_at: string | null
}

export interface RevisionItem {
  revision_number: number
  kind: RevisionKind
  is_material: boolean
  course_label: string
  summary: string
  created_by_name: string
  created_at: string
}

export interface AssignmentItem {
  id: string
  reviewer_id: string
  reviewer_name: string
  state: AssignmentState
  assigned_at: string
  conflict_declared_at: string | null
  conflict_reason: string
  removed_at: string | null
  removal_reason: string
  version: number
}

export interface ReviewItem {
  id: string
  assignment_id: string
  reviewer_id: string
  reviewer_name: string
  revision_number: number
  /** Counts towards a decision on the case as it stands. */
  is_current: boolean
  /** The reviewer had recommended before, and so could already read a score of this application. */
  may_follow_a_score: boolean
  recommendation: Recommendation
  rationale: string
  submitted_at: string
}

/** Whether something must be settled before a decision, and whether anybody can settle it. */
export type OpenQuestion = 'none' | 'waiting' | 'nobody_can_settle'

/** What the caller's authority covers; the server checks each action again when it is taken. */
export interface CaseViewer {
  can_manage: boolean
  can_recommend: boolean
  can_decide: boolean
  can_reconsider: boolean
  can_view_decisions: boolean
  reviewed_this_case: boolean
  assignment_id: string | null
  assignment_version: number | null
}

export interface ApplicationDetail {
  id: string
  reference_code: string
  cycle_id: string
  cycle_label: string
  min_required_reviews: number
  graduate_id: string
  graduate_name: string
  enrollment_id: string | null
  enrollment_label: string
  course_label: string
  state: ApplicationState
  source: 'PORTAL' | 'STAFF_ENTRY' | 'HISTORICAL_IMPORT'
  current_revision: number
  current_material_revision: number
  received_on: string | null
  predecessor_application_id: string | null
  withdrawal_reason: string
  decisions_enabled: boolean
  open_question: OpenQuestion
  checklist: ChecklistItem[]
  revisions: RevisionItem[]
  assignments: AssignmentItem[]
  reviews: ReviewItem[]
  award: { id: string; state: AwardState; version: number } | null
  viewer: CaseViewer
  version: number
  created_at: string
  updated_at: string
}

export interface ApplicationReceipt {
  id: string
  reference_code: string
  state: ApplicationState
  current_revision: number
  current_material_revision: number
  version: number
}

export interface ApplicationCreate {
  cycle_id: string
  graduate_id: string
  course_label: string
}

export interface ApplicationChange {
  course_label?: string
  checklist?: { item_key: string; status: ChecklistStatus; evidence_ref?: string }[]
  summary: string
  is_material?: boolean
}

export interface ApplicationTransition {
  action: ApplicationCommand
  reason?: string
  is_material?: boolean
}

export interface Reconsideration {
  reason: string
  award_action: ReconsiderationAwardAction
}

// --- Reviews and decisions

export interface AssignmentList {
  items: AssignmentItem[]
  /** Empty for anyone who cannot assign reviewers. */
  eligible_reviewers: { user_id: string; name: string }[]
}

export type AssignmentChange = { action: 'ASSIGN'; reviewer_id: string } | { action: 'REMOVE'; reviewer_id: string; reason: string }

export interface AssignmentReceipt {
  application_id: string
  application_state: ApplicationState
  application_version: number
  assignment_id: string
  assignment_state: AssignmentState
  assignment_version: number
  reviewer_id: string
  version: number
}

export interface ConflictCreate {
  reason: string
  expected_application_version: number
}

export interface ReviewCreate {
  recommendation: Recommendation
  rationale: string
  case_revision: number
  expected_application_version: number
}

/** What a person gets back for declaring their own conflict; they can no longer open the case. */
export interface RecusalReceipt {
  id: string
  application_id: string
  user_id: string
  version: number
}

export interface ReviewReceipt {
  id: string
  application_id: string
  application_state: ApplicationState
  application_version: number
  assignment_id: string
  revision_number: number
  version: number
}

export interface DecisionItem {
  id: string
  revision_number: number
  outcome: Outcome
  decided_by_id: string | null
  decided_by_name: string
  decided_at: string | null
  decided_on: string | null
  date_precision: 'EXACT_TIMESTAMP' | 'DATE' | 'UNKNOWN'
  source: 'PORTAL' | 'HISTORICAL_IMPORT'
  supporting_review_id: string | null
  supersedes_id: string | null
  reason: string
}

export interface DecisionCreate {
  outcome: Outcome
  reason: string
  case_revision: number
  supporting_review_id: string
}

export interface DecisionReceipt {
  id: string
  application_id: string
  application_state: ApplicationState
  outcome: Outcome
  revision_number: number
  award_state: AwardState | null
  version: number
}

// --- Awards

export interface AwardTerms {
  starts_on: string | null
  ends_on: string | null
  amount_minor: number | null
  currency: Currency | null
  conditions: string
}

export interface AwardItem {
  id: string
  application_id: string
  reference_code: string
  graduate_id: string
  graduate_name: string
  course_label: string
  state: AwardState
  hold_kind: HoldKind
  activated_at: string | null
  starts_on: string | null
  ends_on: string | null
  amount_minor: number | null
  currency: string
  version: number
  created_at: string
}

export interface AwardStep {
  sequence: number
  action: AwardAction
  from_state: string
  to_state: AwardState
  reason: string
  actor_name: string
  created_at: string
}

export interface AwardDetail extends AwardItem {
  conditions: string
  /** The latest steps, newest first. */
  history: AwardStep[]
}

export interface AwardReceipt {
  id: string
  application_id: string
  state: AwardState
  version: number
}

// --- The graduate's own pages

export interface PortalAward {
  state: AwardState
  starts_on: string | null
  ends_on: string | null
  amount_minor: number | null
  currency: string
  conditions: string
}

export interface PortalApplication {
  id: string
  reference_code: string
  graduate_id: string
  cycle_id: string
  cycle_label: string
  course_label: string
  enrollment_id: string | null
  predecessor_application_id: string | null
  state: PortalState
  current_revision: number
  received_on: string | null
  withdrawal_reason: string
  information_request: string
  checklist: Pick<ChecklistItem, 'item_key' | 'is_required' | 'status'>[]
  award: PortalAward | null
  version: number
  created_at: string
}

export interface PortalPage extends CursorPage<PortalApplication> {
  graduates: { id: string; name: string }[]
  open_cycles: OpenCycle[]
  /** Someone else is looking at this graduate's page, so nothing can be changed. */
  is_preview: boolean
}

export interface PortalReceipt {
  id: string
  reference_code: string
  state: PortalState
  current_revision: number
  version: number
}

export interface PortalChange {
  course_label?: string
  summary: string
  is_material?: boolean
}

export type PortalTransition = { action: 'SUBMIT' } | { action: 'WITHDRAW'; reason: string }

export interface PortalAwardStep {
  sequence: number
  /** The graduate is not told that a hold is for reconsideration: the server sends HOLD for both. */
  action: PortalAwardAction
  state: AwardState
  at: string
}

export interface EligibilityContest {
  state: ContestState
  submitted_at: string
  due_on: string
  resolution_note: string
}

/** What a graduate is told about their result: never a score, a limit, a rank or a rule. */
export interface EligibilitySummary {
  /** Null, with the outcome, while no rules have judged the application. */
  evaluation_id: string | null
  outcome: GateOutcome | null
  /** The applicant was erased, and with them the reasons. */
  details_removed: boolean
  reasons: FactCategory[]
  criteria: { category: FactCategory; weight_bps: number }[]
  evaluated_at: string | null
  can_contest: boolean
  contest: EligibilityContest | null
}

export interface ContestInput {
  evaluation_id: string
  reasons: FactCategory[]
  statement: string
}

export interface ContestReceipt {
  id: string
  application_id: string
  state: ContestState
  due_on: string
  version: number
}

// --- Clients

/** `key` stays the same for every retry of one change, so the server applies it once. */
export interface WriteOptions {
  key: string
}

/** `version` is the version of the record the change was made against. */
export interface ChangeOptions extends WriteOptions {
  version: number
}

export interface StaffApi {
  getSummary(signal?: AbortSignal): Promise<ScholarshipSummary>
  listCycles(cursor: string | null, signal?: AbortSignal): Promise<CursorPage<ScholarshipCycle>>
  getCycle(id: string, signal?: AbortSignal): Promise<ScholarshipCycle>
  createCycle(input: CycleInput, options: WriteOptions): Promise<CycleReceipt>
  updateCycle(id: string, changes: Partial<CycleInput>, options: ChangeOptions): Promise<CycleReceipt>
  moveCycle(id: string, action: CycleCommand, options: ChangeOptions): Promise<CycleReceipt>
  listApplications(query: ApplicationQuery, cursor: string | null, signal?: AbortSignal): Promise<CursorPage<ApplicationItem>>
  getApplication(id: string, signal?: AbortSignal): Promise<ApplicationDetail>
  createApplication(input: ApplicationCreate, options: WriteOptions): Promise<ApplicationReceipt>
  reviseApplication(id: string, change: ApplicationChange, options: ChangeOptions): Promise<ApplicationReceipt>
  moveApplication(id: string, step: ApplicationTransition, options: ChangeOptions): Promise<ApplicationReceipt>
  reconsider(id: string, input: Reconsideration, options: ChangeOptions): Promise<ApplicationReceipt>
  listAssignments(id: string, signal?: AbortSignal): Promise<AssignmentList>
  changeAssignment(id: string, change: AssignmentChange, options: ChangeOptions): Promise<AssignmentReceipt>
  declareConflict(id: string, assignmentId: string, input: ConflictCreate, options: ChangeOptions): Promise<AssignmentReceipt>
  stepAway(id: string, reason: string, options: ChangeOptions): Promise<RecusalReceipt>
  submitReview(assignmentId: string, input: ReviewCreate, options: ChangeOptions): Promise<ReviewReceipt>
  listDecisions(id: string, signal?: AbortSignal): Promise<DecisionItem[]>
  recordDecision(id: string, input: DecisionCreate, options: ChangeOptions): Promise<DecisionReceipt>
  listAwards(filter: { state?: AwardState; applicationId?: string }, cursor: string | null, signal?: AbortSignal): Promise<CursorPage<AwardItem>>
  getAward(id: string, signal?: AbortSignal): Promise<AwardDetail>
  createAward(applicationId: string, terms: AwardTerms, reason: string, options: ChangeOptions): Promise<AwardReceipt>
  updateAward(id: string, changes: Partial<AwardTerms>, options: ChangeOptions): Promise<AwardReceipt>
  moveAward(id: string, action: AwardCommand, reason: string, options: ChangeOptions): Promise<AwardReceipt>
}

/** Whose page a portal write acts on. A previewer reads the page and never writes to it. */
export interface PortalAccess {
  graduateId: string
  isPreview: boolean
}

export interface PortalApi {
  /** An empty `graduateId` means the signed-in graduate's own page. */
  listMine(graduateId: string, cursor: string | null, signal?: AbortSignal): Promise<PortalPage>
  getMine(id: string, signal?: AbortSignal): Promise<PortalApplication>
  start(access: PortalAccess, input: { cycle_id: string; course_label: string }, options: WriteOptions): Promise<PortalReceipt>
  revise(access: PortalAccess, id: string, change: PortalChange, options: ChangeOptions): Promise<PortalReceipt>
  move(access: PortalAccess, id: string, step: PortalTransition, options: ChangeOptions): Promise<PortalReceipt>
  awardHistory(id: string, cursor: string | null, signal?: AbortSignal): Promise<CursorPage<PortalAwardStep>>
  getEligibility(id: string, signal?: AbortSignal): Promise<EligibilitySummary>
  contest(access: PortalAccess, id: string, input: ContestInput, options: WriteOptions): Promise<ContestReceipt>
}
