import { UserFacingError } from './errors'
import type { ApplicationState, AwardState, ScholarshipCycle } from './scholarships'

export type Verdict = 'Award' | 'Decline'
export type Outcome = 'Approved' | 'Declined'

export interface Revision {
  number: number
  at: string
  by: string
  summary: string
  material: boolean
}

export interface Recommendation {
  reviewer: string
  revision: number
  verdict: Verdict
  note: string
  at: string
}

export interface Decision {
  by: string
  revision: number
  outcome: Outcome
  reason: string
  at: string
}

export interface AwardEvent {
  state: AwardState
  by: string
  reason: string
  at: string
}

export interface ScholarshipCase {
  graduateId: string
  cycle: ScholarshipCycle
  course: string
  state: ApplicationState
  revisions: Revision[]
  reviewers: string[]
  recommendations: Recommendation[]
  decisions: Decision[]
  awardHistory: AwardEvent[]
}

export class ScholarshipRuleError extends UserFacingError {}

function fail(message: string): never {
  throw new ScholarshipRuleError(message)
}

const closedStates: readonly ApplicationState[] = ['Approved', 'Declined', 'Withdrawn']
const liveAwardStates: readonly AwardState[] = ['Pending Activation', 'Active', 'On Hold']

export const currentRevision = (c: ScholarshipCase) => c.revisions.at(-1)?.number ?? 1

export const currentMaterialRevision = (c: ScholarshipCase) => {
  for (let i = c.revisions.length - 1; i >= 0; i--) {
    if (c.revisions[i].material) return c.revisions[i].number
  }
  return c.revisions.at(-1)?.number ?? 1
}

export const currentRecommendations = (c: ScholarshipCase) => {
  const baseline = currentMaterialRevision(c)
  return c.recommendations.filter((r) => r.revision >= baseline)
}

export const awardState = (c: ScholarshipCase): AwardState | null => c.awardHistory.at(-1)?.state ?? null

const hasLiveAward = (c: ScholarshipCase) => {
  const state = awardState(c)
  return state !== null && liveAwardStates.includes(state)
}

const normName = (name: string) => name.trim().toLowerCase()

const readiness = (c: ScholarshipCase): ApplicationState => {
  const done = new Set(currentRecommendations(c).map((r) => normName(r.reviewer)))
  return c.reviewers.length > 0 && c.reviewers.every((r) => done.has(normName(r))) ? 'Decision Ready' : 'Under Review'
}

export function newCase(input: Pick<ScholarshipCase, 'graduateId' | 'cycle' | 'course'>, by: string, at: string): ScholarshipCase {
  const graduateId = input.graduateId.trim()
  const course = input.course.trim()
  if (!graduateId) fail('Choose a graduate for this application.')
  if (!course) fail('Enter the course and institution.')
  return {
    graduateId,
    cycle: input.cycle,
    course,
    state: 'Draft',
    revisions: [{ number: 1, at, by: by.trim() || graduateId, summary: 'Application started', material: true }],
    reviewers: [],
    recommendations: [],
    decisions: [],
    awardHistory: [],
  }
}

export function submit(c: ScholarshipCase): ScholarshipCase {
  if (c.state !== 'Draft' && c.state !== 'Needs Information') fail('Only a draft or an application waiting on information can be submitted.')
  return { ...c, state: c.reviewers.length ? readiness(c) : 'Submitted' }
}

export function assignReviewer(c: ScholarshipCase, reviewer: string): ScholarshipCase {
  if (closedStates.includes(c.state)) fail('A closed application takes no new reviewers.')
  const name = reviewer.trim()
  if (!name) fail('Choose a reviewer to assign.')
  const key = normName(name)
  if (c.reviewers.some((r) => normName(r) === key)) return c
  const next = { ...c, reviewers: [...c.reviewers, name] }
  return c.state === 'Draft' || c.state === 'Needs Information' ? next : { ...next, state: readiness(next) }
}

export function recommend(c: ScholarshipCase, reviewer: string, verdict: Verdict, note: string, at: string): ScholarshipCase {
  if (c.state !== 'Under Review' && c.state !== 'Submitted') fail('This application is not open for review.')
  const name = reviewer.trim()
  const key = normName(name)
  const assigned = c.reviewers.find((r) => normName(r) === key)
  if (!assigned) fail(`${name || 'This user'} is not a reviewer on this application.`)
  if (currentRecommendations(c).some((r) => normName(r.reviewer) === key)) fail('Your recommendation on this revision is locked.')
  const next = { ...c, recommendations: [...c.recommendations, { reviewer: assigned, revision: currentRevision(c), verdict, note: note.trim(), at }] }
  return { ...next, state: readiness(next) }
}

export function revise(c: ScholarshipCase, by: string, summary: string, material: boolean, at: string): ScholarshipCase {
  if (closedStates.includes(c.state)) fail('Reconsider a closed application before changing it.')
  const cleanSummary = summary.trim()
  if (!cleanSummary) fail('Describe what changed in this revision.')
  const course = c.course.trim()
  if (!course) fail('Enter the course and institution.')
  const next = {
    ...c,
    course,
    revisions: [...c.revisions, { number: currentRevision(c) + 1, at, by: by.trim() || c.graduateId, summary: cleanSummary, material }],
  }
  if (!material || c.state === 'Draft' || c.state === 'Needs Information') return next
  return next.reviewers.length === 0 ? { ...next, state: 'Submitted' } : { ...next, state: readiness(next) }
}

export function decide(c: ScholarshipCase, by: string, outcome: Outcome, reason: string, at: string): ScholarshipCase {
  if (c.state !== 'Decision Ready' || readiness(c) !== 'Decision Ready') {
    fail('Every reviewer must recommend on the current revision before a decision.')
  }
  const actor = by.trim()
  if (!actor) fail('Identify the approver recording this decision.')
  const actorKey = actor.toLowerCase()
  if (currentRecommendations(c).some((r) => r.reviewer.trim().toLowerCase() === actorKey)) {
    fail('You reviewed this revision, so another approver must decide it.')
  }
  const why = reason.trim()
  if (!why) fail('Give the reason for this decision.')
  const decided = { ...c, state: outcome, decisions: [...c.decisions, { by: actor, revision: currentRevision(c), outcome, reason: why, at }] }
  return reconcileAward(decided, outcome, actor, at)
}

const heldFrom = (c: ScholarshipCase) => c.awardHistory.at(-2)?.state ?? 'Pending Activation'
const reconsiderationHoldReason = 'Under reconsideration'

function reconcileAward(c: ScholarshipCase, outcome: Outcome, by: string, at: string): ScholarshipCase {
  if (outcome === 'Declined') return hasLiveAward(c) ? withAward(c, 'Cancelled', by, 'Declined on reconsideration', at) : c
  const latestAward = c.awardHistory.at(-1)
  if (latestAward?.state === 'On Hold' && latestAward.reason === reconsiderationHoldReason && c.decisions.length > 1) {
    return withAward(c, heldFrom(c), by, 'Confirmed on reconsideration', at)
  }
  return hasLiveAward(c) ? c : withAward(c, 'Pending Activation', by, 'Approved', at)
}

const withAward = (c: ScholarshipCase, state: AwardState, by: string, reason: string, at: string): ScholarshipCase => ({
  ...c,
  awardHistory: [...c.awardHistory, { state, by, reason, at }],
})

export function reconsider(c: ScholarshipCase, by: string, reason: string, at: string): ScholarshipCase {
  if (c.state !== 'Approved' && c.state !== 'Declined') fail('Only a decided application can be reconsidered.')
  if (awardState(c) === 'Completed') fail('A completed award cannot be reconsidered.')
  const actor = by.trim()
  if (!actor) fail('Identify who is reopening this application.')
  const why = reason.trim()
  if (!why) fail('Give the reason for reconsideration.')
  const revision = { number: currentRevision(c) + 1, at, by: actor, summary: `Reconsideration: ${why}`, material: true }
  const nextState: ApplicationState = c.reviewers.length > 0 ? 'Under Review' : 'Submitted'
  const reopened = { ...c, revisions: [...c.revisions, revision], state: nextState }
  const held = awardState(c) === 'Active' || awardState(c) === 'Pending Activation'
  return held ? withAward(reopened, 'On Hold', actor, reconsiderationHoldReason, at) : reopened
}

const allowedAwardTransitions: Partial<Record<AwardState, readonly AwardState[]>> = {
  'Pending Activation': ['Active', 'On Hold', 'Cancelled'],
  Active: ['On Hold', 'Completed', 'Cancelled'],
  'On Hold': ['Pending Activation', 'Active', 'Completed', 'Cancelled'],
}

export function changeAward(c: ScholarshipCase, state: AwardState, by: string, reason: string, at: string): ScholarshipCase {
  if (c.state !== 'Approved') fail('Only an approved application can hold an award.')
  const current = awardState(c)
  if (!current || !hasLiveAward(c)) fail('This award is closed.')
  const actor = by.trim()
  if (!actor) fail('Identify who is recording this award change.')
  if (!(allowedAwardTransitions[current] ?? []).includes(state)) {
    fail(`Cannot move an award from ${current} to ${state}.`)
  }
  const wasEverActive = c.awardHistory.some((e) => e.state === 'Active')
  if (current === 'On Hold' && state === 'Completed' && !wasEverActive) {
    fail('An award must be activated before it can be completed.')
  }
  if (current === 'On Hold' && state === 'Pending Activation' && wasEverActive) {
    fail('An award that has already been active cannot return to Pending Activation.')
  }
  const why = reason.trim()
  if (!why) fail('Give the reason for this award change.')
  return withAward(c, state, actor, why, at)
}
