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

const fail = (message: string): never => {
  throw new ScholarshipRuleError(message)
}

const closedStates: readonly ApplicationState[] = ['Approved', 'Declined', 'Withdrawn']
const liveAwardStates: readonly AwardState[] = ['Pending Activation', 'Active', 'On Hold']

export const currentRevision = (c: ScholarshipCase) => c.revisions.at(-1)?.number ?? 1

export const currentRecommendations = (c: ScholarshipCase) =>
  c.recommendations.filter((r) => r.revision === currentRevision(c))

export const awardState = (c: ScholarshipCase): AwardState | null => c.awardHistory.at(-1)?.state ?? null

const hasLiveAward = (c: ScholarshipCase) => {
  const state = awardState(c)
  return state !== null && liveAwardStates.includes(state)
}

const readiness = (c: ScholarshipCase): ApplicationState => {
  const done = new Set(currentRecommendations(c).map((r) => r.reviewer))
  return c.reviewers.length > 0 && c.reviewers.every((r) => done.has(r)) ? 'Decision Ready' : 'Under Review'
}

export function newCase(input: Pick<ScholarshipCase, 'graduateId' | 'cycle' | 'course'>, by: string, at: string): ScholarshipCase {
  return {
    ...input,
    state: 'Draft',
    revisions: [{ number: 1, at, by, summary: 'Application started', material: true }],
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
  if (c.reviewers.includes(reviewer)) return c
  const next = { ...c, reviewers: [...c.reviewers, reviewer] }
  return c.state === 'Draft' ? next : { ...next, state: readiness(next) }
}

export function recommend(c: ScholarshipCase, reviewer: string, verdict: Verdict, note: string, at: string): ScholarshipCase {
  if (c.state !== 'Under Review' && c.state !== 'Submitted') fail('This application is not open for review.')
  if (!c.reviewers.includes(reviewer)) fail(`${reviewer} is not a reviewer on this application.`)
  if (currentRecommendations(c).some((r) => r.reviewer === reviewer)) fail('Your recommendation on this revision is locked.')
  const next = { ...c, recommendations: [...c.recommendations, { reviewer, revision: currentRevision(c), verdict, note, at }] }
  return { ...next, state: readiness(next) }
}

export function revise(c: ScholarshipCase, by: string, summary: string, material: boolean, at: string): ScholarshipCase {
  if (closedStates.includes(c.state)) fail('Reconsider a closed application before changing it.')
  const next = { ...c, revisions: [...c.revisions, { number: currentRevision(c) + 1, at, by, summary, material }] }
  return !material || c.state === 'Draft' || c.state === 'Needs Information' ? next : { ...next, state: readiness(next) }
}

export function decide(c: ScholarshipCase, by: string, outcome: Outcome, reason: string, at: string): ScholarshipCase {
  if (c.state !== 'Decision Ready') fail('Every reviewer must recommend on the current revision before a decision.')
  if (currentRecommendations(c).some((r) => r.reviewer === by)) fail('You reviewed this revision, so another approver must decide it.')
  if (!reason.trim()) fail('Give the reason for this decision.')
  const decided = { ...c, state: outcome, decisions: [...c.decisions, { by, revision: currentRevision(c), outcome, reason, at }] }
  return reconcileAward(decided, outcome, by, at)
}

const heldFrom = (c: ScholarshipCase) => c.awardHistory.at(-2)?.state ?? 'Pending Activation'

function reconcileAward(c: ScholarshipCase, outcome: Outcome, by: string, at: string): ScholarshipCase {
  if (outcome === 'Declined') return hasLiveAward(c) ? withAward(c, 'Cancelled', by, 'Declined on reconsideration', at) : c
  if (awardState(c) === 'On Hold' && c.decisions.length > 1) return withAward(c, heldFrom(c), by, 'Confirmed on reconsideration', at)
  return hasLiveAward(c) ? c : withAward(c, 'Pending Activation', by, 'Approved', at)
}

const withAward = (c: ScholarshipCase, state: AwardState, by: string, reason: string, at: string): ScholarshipCase => ({
  ...c,
  awardHistory: [...c.awardHistory, { state, by, reason, at }],
})

export function reconsider(c: ScholarshipCase, by: string, reason: string, at: string): ScholarshipCase {
  if (c.state !== 'Approved' && c.state !== 'Declined') fail('Only a decided application can be reconsidered.')
  if (!reason.trim()) fail('Give the reason for reconsideration.')
  const revision = { number: currentRevision(c) + 1, at, by, summary: `Reconsideration: ${reason}`, material: true }
  const reopened = { ...c, revisions: [...c.revisions, revision], state: 'Under Review' as ApplicationState }
  const held = awardState(c) === 'Active' || awardState(c) === 'Pending Activation'
  return held ? withAward(reopened, 'On Hold', by, 'Under reconsideration', at) : reopened
}

export function changeAward(c: ScholarshipCase, state: AwardState, by: string, reason: string, at: string): ScholarshipCase {
  if (c.state !== 'Approved') fail('Only an approved application can hold an award.')
  if (!hasLiveAward(c)) fail('This award is closed.')
  if (!reason.trim()) fail('Give the reason for this award change.')
  return withAward(c, state, by, reason, at)
}
