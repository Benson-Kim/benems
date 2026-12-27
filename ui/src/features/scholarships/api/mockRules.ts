import { UserFacingError } from '@/lib/errors'
import { orgTodayIso } from '@/lib/dates'
import type { StoredRecord } from '@/lib/storeTypes'
import type {
  ApplicationState,
  AwardAction,
  AwardCommand,
  AwardState,
  ChecklistStatus,
  HoldKind,
  Outcome,
  Recommendation,
  ReconsiderationAwardAction,
} from '../model/enums'
import { missingForActivation } from '../model/viewModels'
import type { AssignmentItem, AwardStep, AwardTerms, ChecklistItem, CycleInput, DecisionItem, RevisionItem } from './types'

// The server's rules, kept small, so the demo behaves like the real thing. The server never relies on them.

export interface CycleRecord extends StoredRecord, CycleInput {
  state: 'DRAFT' | 'OPEN' | 'CLOSED'
  created_at: string
  updated_at: string
}

export interface DemoReview {
  id: string
  assignment_id: string
  reviewer_id: string
  reviewer_name: string
  revision_number: number
  recommendation: Recommendation
  rationale: string
  submitted_at: string
}

export interface DemoAward extends AwardTerms {
  id: string
  state: AwardState
  hold_kind: HoldKind
  pre_hold_state: AwardState | null
  activated_at: string | null
  created_at: string
  version: number
  history: AwardStep[]
}

export interface CaseRecord extends StoredRecord {
  cycle_id: string
  graduate_id: string
  course_label: string
  state: ApplicationState
  source: 'PORTAL' | 'STAFF_ENTRY' | 'HISTORICAL_IMPORT'
  current_revision: number
  current_material_revision: number
  received_on: string | null
  withdrawal_reason: string
  checklist: ChecklistItem[]
  revisions: RevisionItem[]
  assignments: AssignmentItem[]
  reviews: DemoReview[]
  decisions: DecisionItem[]
  award: DemoAward | null
  conflicts: { user_id: string; reason: string; declared_at: string }[]
  portal_version: number
  created_at: string
  updated_at: string
}

export type CaseFields = Omit<CaseRecord, keyof StoredRecord>

export interface Person {
  id: string
  name: string
}

/** Who is acting, and when. */
export interface Act extends Person {
  at: string
}

export const refuse = (message: string, code = 'invalid_state_transition'): never => {
  throw new UserFacingError(message, { code })
}

const UNDECIDED: readonly ApplicationState[] = ['DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'NEEDS_INFORMATION', 'DECISION_READY']
export const isUndecided = (state: ApplicationState) => UNDECIDED.includes(state)
const WITH_STAFF: readonly ApplicationState[] = ['SUBMITTED', 'UNDER_REVIEW', 'DECISION_READY']
const LIVE: readonly AwardState[] = ['PENDING_ACTIVATION', 'ACTIVE', 'ON_HOLD']

const said = (state: string) => state.toLowerCase().replaceAll('_', ' ')
const wrongState = (state: ApplicationState, step: string) => refuse(`An application that is ${said(state)} cannot ${step}.`)

export const cycleTakesApplications = (cycle: CycleRecord, today = orgTodayIso()) =>
  cycle.state === 'OPEN' && (!cycle.opens_on || cycle.opens_on <= today) && (!cycle.closes_on || today <= cycle.closes_on)

export const supporting = (c: CaseFields) => {
  const active = new Set(c.assignments.filter((a) => a.state === 'ASSIGNED').map((a) => a.id))
  const newest = new Map<string, number>()
  for (const review of c.reviews) newest.set(review.reviewer_id, Math.max(newest.get(review.reviewer_id) ?? 0, review.revision_number))
  return c.reviews.filter(
    (review) =>
      review.revision_number >= c.current_material_revision &&
      active.has(review.assignment_id) &&
      newest.get(review.reviewer_id) === review.revision_number,
  )
}

const isReady = (c: CaseFields, needed: number) =>
  supporting(c).length >= needed && c.checklist.every((item) => !item.is_required || item.status === 'VERIFIED' || item.status === 'WAIVED')

function position(c: CaseFields, needed: number): ApplicationState {
  if (!c.assignments.some((a) => a.state === 'ASSIGNED')) return 'SUBMITTED'
  return isReady(c, needed) ? 'DECISION_READY' : 'UNDER_REVIEW'
}

export const reassess = (c: CaseFields, needed: number): CaseFields =>
  WITH_STAFF.includes(c.state) ? { ...c, state: position(c, needed) } : c

function withRevision(c: CaseFields, kind: RevisionItem['kind'], summary: string, isMaterial: boolean, act: Act): CaseFields {
  const number = c.current_revision + 1
  return {
    ...c,
    current_revision: number,
    current_material_revision: isMaterial ? number : c.current_material_revision,
    revisions: [
      ...c.revisions,
      { revision_number: number, kind, is_material: isMaterial, course_label: c.course_label, summary, created_by_name: act.name, created_at: act.at },
    ],
  }
}

export function newCase(input: { cycle: CycleRecord; graduateId: string; course: string; source: CaseFields['source'] }, act: Act): CaseFields {
  return {
    cycle_id: input.cycle.id,
    graduate_id: input.graduateId,
    course_label: input.course,
    state: 'DRAFT',
    source: input.source,
    current_revision: 1,
    current_material_revision: 1,
    received_on: null,
    withdrawal_reason: '',
    checklist: input.cycle.required_checklist_keys.map((item_key) => ({
      item_key,
      is_required: true,
      status: 'PENDING',
      evidence_ref: '',
      verified_by_name: '',
      verified_at: null,
    })),
    revisions: [
      { revision_number: 1, kind: 'INITIAL', is_material: true, course_label: input.course, summary: 'Application started.', created_by_name: act.name, created_at: act.at },
    ],
    assignments: [],
    reviews: [],
    decisions: [],
    award: null,
    conflicts: [],
    portal_version: 1,
    created_at: act.at,
    updated_at: act.at,
  }
}

export function submit(c: CaseFields, cycle: CycleRecord): CaseFields {
  if (c.state !== 'DRAFT' && c.state !== 'NEEDS_INFORMATION') return wrongState(c.state, 'be submitted')
  if (c.state === 'DRAFT' && !cycleTakesApplications(cycle)) refuse('This cycle is not taking applications.', 'cycle_closed')
  return { ...c, state: position(c, cycle.min_required_reviews), received_on: c.received_on ?? orgTodayIso() }
}

export function requestInformation(c: CaseFields, reason: string, act: Act): CaseFields {
  if (!WITH_STAFF.includes(c.state)) return wrongState(c.state, 'be sent back for information')
  return { ...withRevision(c, 'INFORMATION_REQUESTED', reason, false, act), state: 'NEEDS_INFORMATION' }
}

export function recordInformation(c: CaseFields, reason: string, isMaterial: boolean, needed: number, act: Act): CaseFields {
  if (c.state !== 'NEEDS_INFORMATION') return wrongState(c.state, 'have information recorded')
  const revised = withRevision(c, 'INFORMATION_RECORDED', reason, isMaterial, act)
  return { ...revised, state: position(revised, needed) }
}

export function withdraw(c: CaseFields, reason: string, act: Act): CaseFields {
  if (!UNDECIDED.includes(c.state)) return wrongState(c.state, 'be withdrawn')
  const award = c.award && LIVE.includes(c.award.state) ? moved(c.award, 'CANCEL', 'CANCELLED', 'The application was withdrawn.', act) : c.award
  return { ...c, state: 'WITHDRAWN', withdrawal_reason: reason, award }
}

export interface CaseChange {
  course?: string
  checklist?: readonly { item_key: string; status: ChecklistStatus; evidence_ref?: string }[]
  summary: string
  declaredMaterial: boolean
  byGraduate: boolean
}

export function revise(c: CaseFields, change: CaseChange, needed: number, act: Act): CaseFields {
  const allowed = change.byGraduate ? c.state === 'DRAFT' || c.state === 'NEEDS_INFORMATION' : UNDECIDED.includes(c.state)
  if (change.course === undefined && !change.checklist?.length && !(change.byGraduate && change.declaredMaterial)) refuse('Send at least one field to change.', 'validation_failed')
  if (!allowed) return wrongState(c.state, 'be changed')
  const course = change.course ?? c.course_label
  let isMaterial = change.declaredMaterial || course !== c.course_label
  const changes = new Map(change.checklist?.map((item) => [item.item_key, item]))
  const checklist = c.checklist.map((item) => {
    const next = changes.get(item.item_key)
    if (!next) return item
    const evidence_ref = next.evidence_ref ?? item.evidence_ref
    if (next.status === item.status && evidence_ref === item.evidence_ref) return item
    if (item.is_required) isMaterial = true
    const isSettled = next.status === 'VERIFIED' || next.status === 'WAIVED'
    return { ...item, status: next.status, evidence_ref, verified_by_name: isSettled ? act.name : '', verified_at: isSettled ? act.at : null }
  })
  const isSame = course === c.course_label && checklist.every((item, at) => item === c.checklist[at])
  if (!change.byGraduate && isSame) refuse('This changes nothing on the application.', 'validation_failed')
  const revised = withRevision({ ...c, course_label: course, checklist }, 'AMENDMENT', change.summary, isMaterial, act)
  return reassess(revised, needed)
}

// --- Reviewers

const newId = () => crypto.randomUUID()

export function assign(c: CaseFields, reviewer: Person, needed: number, act: Act): CaseFields {
  if (!WITH_STAFF.includes(c.state) && c.state !== 'NEEDS_INFORMATION') return wrongState(c.state, 'take reviewers')
  if (reviewer.id === act.id) refuse('Ask another coordinator to assign you.')
  const current = c.assignments.find((a) => a.reviewer_id === reviewer.id)
  if (current?.state === 'CONFLICT_DECLARED') refuse('This person declared a conflict of interest and cannot review this application.')
  if (current?.state === 'ASSIGNED') refuse('This person is already assigned to this application.')
  const row: AssignmentItem = {
    id: current?.id ?? newId(),
    reviewer_id: reviewer.id,
    reviewer_name: reviewer.name,
    state: 'ASSIGNED',
    assigned_at: act.at,
    conflict_declared_at: null,
    conflict_reason: '',
    removed_at: null,
    removal_reason: '',
    version: (current?.version ?? 0) + 1,
  }
  return reassess({ ...c, assignments: [...c.assignments.filter((a) => a !== current), row] }, needed)
}

const changeAssignment = (c: CaseFields, id: string, change: Partial<AssignmentItem>): AssignmentItem[] =>
  c.assignments.map((a) => (a.id === id ? { ...a, ...change, version: a.version + 1 } : a))

export function removeReviewer(c: CaseFields, reviewerId: string, reason: string, needed: number, act: Act): CaseFields {
  if (!UNDECIDED.includes(c.state)) return wrongState(c.state, 'change reviewers')
  if (reviewerId === act.id) refuse('You cannot remove yourself. Declare a conflict of interest instead.')
  const row = c.assignments.find((a) => a.reviewer_id === reviewerId && a.state === 'ASSIGNED')
  if (!row) return refuse('Only an assigned reviewer can be removed.')
  return reassess({ ...c, assignments: changeAssignment(c, row.id, { state: 'REMOVED', removed_at: act.at, removal_reason: reason }) }, needed)
}

export function recuse(c: CaseFields, userId: string, reason: string, needed: number, act: Act): CaseFields {
  if (c.conflicts.some((conflict) => conflict.user_id === userId)) refuse('A conflict of interest is already declared.')
  const row = c.assignments.find((a) => a.reviewer_id === userId)
  const assignments = row ? changeAssignment(c, row.id, { state: 'CONFLICT_DECLARED', conflict_declared_at: act.at, conflict_reason: reason }) : c.assignments
  return reassess({ ...c, assignments, conflicts: [...c.conflicts, { user_id: userId, reason, declared_at: act.at }] }, needed)
}

export function review(
  c: CaseFields,
  input: { recommendation: Recommendation; rationale: string; case_revision: number },
  needed: number,
  act: Act,
): CaseFields {
  const row = c.assignments.find((a) => a.reviewer_id === act.id && a.state === 'ASSIGNED')
  if (!row) return refuse('Only an assigned reviewer can recommend.')
  if (c.state !== 'UNDER_REVIEW' && c.state !== 'DECISION_READY') return wrongState(c.state, 'be reviewed')
  if (input.case_revision !== c.current_revision) refuse('This application changed since you loaded it.', 'stale_version')
  if (c.reviews.some((r) => r.reviewer_id === act.id && r.revision_number >= c.current_material_revision)) {
    refuse('You have already recommended on this application as it stands.', 'review_locked')
  }
  const saved: DemoReview = {
    id: newId(),
    assignment_id: row.id,
    reviewer_id: act.id,
    reviewer_name: act.name,
    revision_number: c.current_revision,
    recommendation: input.recommendation,
    rationale: input.rationale,
    submitted_at: act.at,
  }
  return reassess({ ...c, reviews: [...c.reviews, saved], assignments: changeAssignment(c, row.id, {}) }, needed)
}

// --- Decisions

export const reviewedThisCase = (c: CaseFields, userId: string) =>
  c.reviews.some((r) => r.reviewer_id === userId && r.revision_number >= c.current_material_revision)

export function decide(
  c: CaseFields,
  input: { outcome: Outcome; reason: string; case_revision: number; supporting_review_id: string },
  needed: number,
  act: Act,
): CaseFields {
  if (reviewedThisCase(c, act.id)) refuse('You reviewed this application, so another approver must decide it.', 'permission_denied')
  if (c.state !== 'DECISION_READY') return wrongState(c.state, 'be decided')
  if (input.case_revision !== c.current_revision) refuse('This application changed since you loaded it.', 'stale_version')
  if (!isReady(c, needed)) refuse('This application needs more current recommendations before a decision.')
  if (!supporting(c).some((r) => r.id === input.supporting_review_id)) refuse('Choose a current recommendation to support this decision.', 'validation_failed')
  const decision: DecisionItem = {
    id: newId(),
    revision_number: c.current_revision,
    outcome: input.outcome,
    decided_by_id: act.id,
    decided_by_name: act.name,
    decided_at: act.at,
    decided_on: null,
    date_precision: 'EXACT_TIMESTAMP',
    source: 'PORTAL',
    supporting_review_id: input.supporting_review_id,
    supersedes_id: c.decisions.at(-1)?.id ?? null,
    reason: input.reason,
  }
  return { ...c, state: input.outcome, decisions: [...c.decisions, decision], award: c.award && afterDecision(c.award, input.outcome, act) }
}

function afterDecision(award: DemoAward, outcome: Outcome, act: Act): DemoAward {
  if (!LIVE.includes(award.state)) return award
  if (outcome === 'DECLINED') return moved(award, 'CANCEL', 'CANCELLED', 'The application was declined.', act)
  return award.hold_kind === 'RECONSIDERATION' ? moved(award, 'RESUME', award.pre_hold_state ?? 'PENDING_ACTIVATION', 'The approval was confirmed.', act) : award
}

export function reconsider(c: CaseFields, reason: string, action: ReconsiderationAwardAction, needed: number, act: Act): CaseFields {
  if (c.state !== 'APPROVED' && c.state !== 'DECLINED') return wrongState(c.state, 'be reconsidered')
  if (c.award?.state === 'COMPLETED') refuse('A completed award cannot be reconsidered.')
  const reopened = withRevision(c, 'RECONSIDERATION', reason, true, act)
  let award = c.award
  if (award && LIVE.includes(award.state)) {
    if (action === 'CANCEL') award = moved(award, 'CANCEL', 'CANCELLED', reason, act)
    else if (award.state !== 'ON_HOLD') award = moved(award, 'RECONSIDERATION_HOLD', 'ON_HOLD', reason, act)
  }
  return { ...reopened, state: position(reopened, needed), award }
}

// --- Awards

function moved(award: DemoAward, action: AwardAction, state: AwardState, reason: string, act: Act): DemoAward {
  const isHeld = state === 'ON_HOLD'
  return {
    ...award,
    state,
    hold_kind: isHeld ? (action === 'HOLD' ? 'MANUAL' : 'RECONSIDERATION') : '',
    pre_hold_state: isHeld ? award.state : null,
    activated_at: action === 'ACTIVATE' ? act.at : award.activated_at,
    version: award.version + 1,
    history: [
      ...award.history,
      { sequence: award.history.length + 1, action, from_state: award.state, to_state: state, reason, actor_name: act.name, created_at: act.at },
    ],
  }
}

export function createAward(c: CaseFields, terms: AwardTerms, reason: string, act: Act): CaseFields {
  if (c.award) refuse('This application already has an award.', 'duplicate_award')
  if (c.state !== 'APPROVED') return wrongState(c.state, 'hold an award')
  return {
    ...c,
    award: {
      ...terms,
      id: newId(),
      state: 'PENDING_ACTIVATION',
      hold_kind: '',
      pre_hold_state: null,
      activated_at: null,
      created_at: act.at,
      version: 1,
      history: [{ sequence: 1, action: 'CREATE', from_state: '', to_state: 'PENDING_ACTIVATION', reason, actor_name: act.name, created_at: act.at }],
    },
  }
}

export function changeAwardTerms(award: DemoAward, changes: Partial<AwardTerms>): DemoAward {
  if (!LIVE.includes(award.state)) return refuse('This award has ended and cannot be changed.')
  const next = { ...award, ...changes, version: award.version + 1 }
  if (award.activated_at !== null) {
    if (next.amount_minor !== award.amount_minor || next.currency !== award.currency) refuse('The amount is fixed once an award has been active.')
    if (missingForActivation(next).length > 0) refuse('An award that has been active keeps its dates and conditions.', 'validation_failed')
  }
  return next
}

export function moveAward(award: DemoAward, command: AwardCommand, applicationState: ApplicationState, reason: string, act: Act): DemoAward {
  if (!LIVE.includes(award.state)) return refuse('This award has ended and cannot be changed.')
  if (command === 'CANCEL') return moved(award, 'CANCEL', 'CANCELLED', reason, act)
  if (command === 'HOLD' && award.state !== 'ON_HOLD') return moved(award, 'HOLD', 'ON_HOLD', reason, act)
  if (applicationState !== 'APPROVED') return refuse('The application is being reconsidered, so its award cannot move on.')
  if (command === 'ACTIVATE' && award.state === 'PENDING_ACTIVATION') {
    if (missingForActivation(award).length > 0) refuse('Add the start date, end date and conditions before activating this award.', 'validation_failed')
    return moved(award, 'ACTIVATE', 'ACTIVE', reason, act)
  }
  if (command === 'RESUME' && award.hold_kind === 'MANUAL') return moved(award, 'RESUME', award.pre_hold_state ?? 'PENDING_ACTIVATION', reason, act)
  if (command === 'COMPLETE' && award.state === 'ACTIVE') return moved(award, 'COMPLETE', 'COMPLETED', reason, act)
  return refuse(`An award that is ${said(award.state)} cannot take the step ${said(command)}.`)
}

export const isLive = (award: DemoAward | null): award is DemoAward => award !== null && LIVE.includes(award.state)
