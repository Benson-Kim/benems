import type { RubricItem, ShortlistPage } from '../api/rubricsApi'
import type { ApplicationDetail, AwardDetail, AwardTerms, ReviewItem } from '../api/types'
import type { ApplicationCommand, ApplicationState, AwardCommand, AwardState, ChecklistStatus, CycleCommand, CycleState, HoldKind, PortalState, ReconsiderationAwardAction } from './enums'
import { checklistLabel, recommendations } from './enums'

/** What a section offers. `refusal` explains why a person who might expect the action cannot take it. */
export interface Offer {
  readonly allowed: boolean
  readonly refusal: string | null
}

const allow: Offer = { allowed: true, refusal: null }
const refuse = (refusal: string): Offer => ({ allowed: false, refusal })
/** The action has no place here at all, so nothing is said about it. */
const absent: Offer = { allowed: false, refusal: null }

const WITH_STAFF: readonly ApplicationState[] = ['SUBMITTED', 'UNDER_REVIEW', 'DECISION_READY']
const TAKES_REVIEWERS: readonly ApplicationState[] = [...WITH_STAFF, 'NEEDS_INFORMATION']
const DECIDED: readonly ApplicationState[] = ['APPROVED', 'DECLINED']
const LIVE_AWARD: readonly AwardState[] = ['PENDING_ACTIVATION', 'ACTIVE', 'ON_HOLD']

export const isDecided = (state: ApplicationState) => DECIDED.includes(state)
export const isLiveAward = (state: AwardState) => LIVE_AWARD.includes(state)

export const POLICY_HOLD =
  'Final decisions are on hold until the board ratifies the scholarship policy. Applications can still be reviewed and recommended on.'
export const REVIEWED_IT = 'You reviewed this application, so another approver must decide it.'

/** The words say nothing about the question itself, which could tell a reader the result. */
export const openQuestionNotice = ({ open_question: question }: Pick<ApplicationDetail, 'open_question'>): string | null => {
  if (question === 'none') return null
  const notice = 'This application has an open question that must be settled before a decision.'
  return question === 'waiting' ? notice : `${notice} Nobody can settle it now, so another person needs approver access.`
}

export const policyNotice = (decisionsEnabled: boolean): string | null => (decisionsEnabled ? null : POLICY_HOLD)

/** The recommendations that can support a decision, newest first. */
export const supportingReviews = (detail: Pick<ApplicationDetail, 'reviews'>): ReviewItem[] => detail.reviews.filter((review) => review.is_current)

export function assignOffer(detail: ApplicationDetail): Offer {
  if (!detail.viewer.can_manage) return absent
  return TAKES_REVIEWERS.includes(detail.state) ? allow : absent
}

/** A person removes other reviewers only: stepping away from their own review is declaring a conflict. */
export const canRemoveReviewer = (detail: ApplicationDetail, reviewerId: string, userId: string) =>
  detail.viewer.can_manage && detail.state !== 'DRAFT' && !isDecided(detail.state) && detail.state !== 'WITHDRAWN' && reviewerId !== userId

export function recommendOffer(detail: ApplicationDetail, userId: string): Offer {
  if (!detail.viewer.assignment_id || !detail.viewer.can_recommend) return absent
  const latest = Math.max(0, ...detail.reviews.filter((review) => review.reviewer_id === userId).map((review) => review.revision_number))
  if (detail.state !== 'UNDER_REVIEW' && detail.state !== 'DECISION_READY') return refuse('This application is not open for recommendations right now.')
  if (latest >= detail.current_material_revision) {
    return refuse('Your recommendation is recorded and locked. You can make another only after a change that makes earlier recommendations stop counting.')
  }
  return allow
}

const SETTLED: readonly ChecklistStatus[] = ['VERIFIED', 'WAIVED']

function decisionNeeds({ checklist }: ApplicationDetail): string {
  const open = checklist.filter((item) => item.is_required && !SETTLED.includes(item.status)).map((item) => checklistLabel(item.item_key))
  if (open.length === 0) return 'A decision needs more current recommendations.'
  return `A decision needs enough current recommendations, and these checklist items verified or waived: ${open.join(', ')}.`
}

export function decideOffer(detail: ApplicationDetail): Offer {
  if (!TAKES_REVIEWERS.includes(detail.state)) return absent
  if (!detail.viewer.can_decide) return detail.state === 'DECISION_READY' ? refuse('Only a scholarship approver can record the decision.') : absent
  if (detail.viewer.reviewed_this_case) return refuse(REVIEWED_IT)
  if (!detail.decisions_enabled) return refuse(POLICY_HOLD)
  if (detail.open_question !== 'none') return refuse('The open question on this application must be settled first.')
  if (detail.state !== 'DECISION_READY') return refuse(decisionNeeds(detail))
  return supportingReviews(detail).length > 0 ? allow : refuse('There is no current recommendation to support a decision.')
}

export function reconsiderOffer(detail: ApplicationDetail): Offer {
  if (!isDecided(detail.state)) return absent
  if (!detail.viewer.can_reconsider) return refuse('Only a scholarship approver can reopen a decided application.')
  return detail.award?.state === 'COMPLETED' ? refuse('A completed award cannot be reconsidered.') : allow
}

/** What reopening can do to the award. Empty when there is no live award to act on. */
export const reconsiderChoices = (award: ApplicationDetail['award']): readonly ReconsiderationAwardAction[] =>
  award && isLiveAward(award.state) ? ['HOLD', 'CANCEL'] : []

export function caseCommands(detail: ApplicationDetail): readonly Exclude<ApplicationCommand, 'SUBMIT'>[] {
  if (!detail.viewer.can_manage) return []
  if (detail.state === 'WITHDRAWN' || isDecided(detail.state)) return []
  if (WITH_STAFF.includes(detail.state)) return ['REQUEST_INFORMATION', 'WITHDRAW']
  if (detail.state === 'NEEDS_INFORMATION') return ['RECORD_INFORMATION', 'WITHDRAW']
  return ['WITHDRAW']
}

export const canEditChecklist = (detail: ApplicationDetail) =>
  detail.viewer.can_manage && !isDecided(detail.state) && detail.state !== 'WITHDRAWN' && detail.checklist.length > 0

export const canCreateAward = (detail: ApplicationDetail) => detail.viewer.can_manage && detail.state === 'APPROVED' && detail.award === null

const MISSING_LABELS = { starts_on: 'a start date', ends_on: 'an end date', conditions: 'the conditions' } as const

/** What an award still needs before it can start. */
export function missingForActivation(terms: Pick<AwardTerms, 'starts_on' | 'ends_on' | 'conditions'>): string[] {
  const missing: string[] = []
  if (!terms.starts_on) missing.push(MISSING_LABELS.starts_on)
  if (!terms.ends_on) missing.push(MISSING_LABELS.ends_on)
  if (!terms.conditions.trim()) missing.push(MISSING_LABELS.conditions)
  return missing
}

/** The steps the server would accept from here, so no other is offered. */
export function awardCommands(state: AwardState, holdKind: HoldKind, applicationState: ApplicationState): readonly AwardCommand[] {
  if (!isLiveAward(state)) return []
  const approved = applicationState === 'APPROVED'
  switch (state) {
    case 'PENDING_ACTIVATION':
      return approved ? ['ACTIVATE', 'HOLD', 'CANCEL'] : ['HOLD', 'CANCEL']
    case 'ACTIVE':
      return approved ? ['HOLD', 'COMPLETE', 'CANCEL'] : ['HOLD', 'CANCEL']
    case 'ON_HOLD':
      return approved && holdKind === 'MANUAL' ? ['RESUME', 'CANCEL'] : ['CANCEL']
    default:
      return []
  }
}

/** "KES 45,000.00", from the smallest unit the server keeps. */
export const awardAmount = ({ amount_minor: minor, currency }: { amount_minor: number | null; currency: string }): string =>
  minor === null ? 'Not set' : `${currency} ${(minor / 100).toLocaleString('en-KE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

/** The amount is fixed from the moment an award first runs. */
export const amountIsFixed = (award: Pick<AwardDetail, 'activated_at'>) => award.activated_at !== null

export interface Confirmation {
  readonly title: string
  readonly consequence: string
  readonly confirm: string
  readonly permanent: boolean
}

/** A choice made about one revision of a case. It lapses when the case moves on, so nobody signs what they have not read. */
export interface RevisionChoice<T> {
  readonly value: T
  readonly revision: number
}
export const choiceOn = <T>(choice: RevisionChoice<T> | null, revision: number): T | null => (choice?.revision === revision ? choice.value : null)
export const CHOOSE_AGAIN = 'This application changed after you chose. Read the latest details, then choose again.'

/** The recommendation a decision will name: never one the approver did not pick, unless there is only one. */
export function supportingChoice(reviews: readonly ReviewItem[], chosenId: string): ReviewItem | null {
  if (chosenId === '') return reviews.length === 1 ? reviews[0] : null
  return reviews.find((review) => review.id === chosenId) ?? null
}

/** Why no recommendation is listed. */
export function noReviewsMessage({ viewer }: Pick<ApplicationDetail, 'viewer'>): string {
  if (!viewer.can_view_decisions) return 'You have not made a recommendation yet. You see only your own here.'
  if (viewer.assignment_id !== null && !viewer.reviewed_this_case) return 'Other reviewers’ recommendations are hidden until you have made your own.'
  return 'No recommendation is open to you yet.'
}

type AwardStanding = { readonly state: AwardState } | null

const NO_SECOND_AWARD = 'This is permanent: the application can never be given another award.'

export const awardConfirmations: Record<AwardCommand, Confirmation> = {
  ACTIVATE: { title: 'Activate this award?', consequence: 'The award starts, its amount can no longer be changed, and the graduate is told.', confirm: 'Activate award', permanent: false },
  HOLD: { title: 'Put this award on hold?', consequence: 'The graduate sees the award as on hold until someone resumes it.', confirm: 'Put on hold', permanent: false },
  RESUME: { title: 'Resume this award?', consequence: 'The award goes back to where it was before the hold, and the graduate is told.', confirm: 'Resume award', permanent: false },
  COMPLETE: { title: 'Complete this award?', consequence: `The award ends as completed and its decision can no longer be reconsidered. ${NO_SECOND_AWARD}`, confirm: 'Complete award', permanent: true },
  CANCEL: { title: 'Cancel this award?', consequence: `The award ends now and the graduate is told. ${NO_SECOND_AWARD}`, confirm: 'Cancel award', permanent: true },
}

export const withdrawalConsequence = (award: AwardStanding) =>
  `The graduate reads this reason on their page. A withdrawn application cannot be reopened.${
    award && isLiveAward(award.state) ? ` Its award is cancelled now. ${NO_SECOND_AWARD}` : ''
  }`

export const withdrawalConfirmation = (detail: Pick<ApplicationDetail, 'graduate_name' | 'award'>): Confirmation => ({
  title: `Withdraw ${detail.graduate_name}'s application?`,
  consequence: withdrawalConsequence(detail.award),
  confirm: 'Withdraw application',
  permanent: true,
})

export const conflictConfirmation = (reviewerName: string): Confirmation => ({
  title: `Record a conflict for ${reviewerName}?`,
  consequence: 'This cannot be undone. They lose access to this application now, their recommendation stops counting, and they can never review or decide it.',
  confirm: 'Record conflict',
  permanent: true,
})

export const newAwardConfirmation = (graduateName: string): Confirmation => ({
  title: `Create an award for ${graduateName}?`,
  consequence: 'The graduate sees the award at once, not started yet. An application has only one award ever, so if this one is cancelled another cannot be created.',
  confirm: 'Create award',
  permanent: false,
})

export const stepAwayConfirmation: Confirmation = {
  title: 'Step away from this application?',
  consequence: 'You lose access to it now, and you can never review or decide it. Only a new application from the graduate could reach you again.',
  confirm: 'Step away',
  permanent: true,
}

export function cycleConfirmation(command: CycleCommand, cycle: { label: string; state: CycleState }): Confirmation {
  if (command === 'CLOSE') {
    return {
      title: `Close ${cycle.label}?`,
      consequence: 'Graduates can no longer start or send an application in this cycle. Applications already sent carry on, and you can reopen the cycle later.',
      confirm: 'Close cycle',
      permanent: false,
    }
  }
  const fixed = cycle.state === 'DRAFT' ? ' The number of recommendations and the checklist can no longer be changed.' : ''
  return {
    title: `${cycle.state === 'DRAFT' ? 'Open' : 'Reopen'} ${cycle.label}?`,
    consequence: `Graduates can start and send applications between the cycle's dates.${fixed}`,
    confirm: cycle.state === 'DRAFT' ? 'Open cycle' : 'Reopen cycle',
    permanent: false,
  }
}

/** Why this person cannot open the cycle with the saved draft, or null when they can. */
export function whyNotOpen(
  draft: Pick<RubricItem, 'is_mine' | 'can_open' | 'dpia_reference_code'> | null,
  { hasEdits, hasConflict }: { hasEdits: boolean; hasConflict: boolean },
): string | null {
  if (!draft) return 'Save the rules first. Someone who wrote none of them then opens the cycle.'
  if (hasConflict) return 'You have a conflict of interest with an application in this cycle, so someone else has to open it.'
  if (draft.is_mine || hasEdits) return 'You wrote some of these rules, so someone else has to open the cycle with them.'
  if (!draft.dpia_reference_code) return 'Record the reference of the data protection assessment before the cycle opens.'
  return draft.can_open ? null : 'You cannot open this cycle.'
}

export const openingConfirmation = (cycle: { label: string }): Confirmation => ({
  title: `Open ${cycle.label} with these rules?`,
  consequence:
    "Graduates can start and send applications between the cycle's dates. These rules, who sees scores, the number of recommendations and the checklist are then settled. Only a change that a second person approves can replace the rules.",
  confirm: 'Open cycle',
  permanent: true,
})

export const amendmentConfirmation = (cycle: { label: string }): Confirmation => ({
  title: 'Approve this change?',
  consequence: `Every application sent in ${cycle.label} is judged again by the new rules at once. The earlier rules and results are kept, and this cannot be undone except by another change.`,
  confirm: 'Approve change',
  permanent: true,
})

/** What the reader of a shortlist is not being shown, and why. */
export function shortlistNotice(page: Pick<ShortlistPage, 'ranks_shown' | 'score_visibility_policy' | 'awaiting_my_review'>): string[] {
  const notices: string[] = []
  const { awaiting_my_review: waiting } = page
  if (waiting > 0) {
    notices.push(
      page.score_visibility_policy === 'blind_until_recommendation_submitted'
        ? `${waiting === 1 ? 'One application is' : `${waiting} applications are`} waiting for your recommendation. Each score opens once you have recommended, so that it cannot sway you.`
        : `${waiting === 1 ? 'One application is' : `${waiting} applications are`} waiting for your recommendation.`,
    )
  }
  if (page.score_visibility_policy === 'coordinator_triage_only') notices.push('In this cycle only coordinators see scores.')
  if (!page.ranks_shown) notices.push('Places are left out, because you may not see every application in this cycle.')
  return notices
}

function approvalMeans(award: AwardStanding): string {
  if (!award) return 'An award can then be created.'
  return isLiveAward(award.state) ? 'An award held for this reconsideration is released.' : 'Its award has ended, and it can never be given another.'
}

export function decisionConfirmation(
  outcome: 'APPROVED' | 'DECLINED',
  detail: Pick<ApplicationDetail, 'graduate_name' | 'award'>,
  review: Pick<ReviewItem, 'reviewer_name' | 'recommendation'>,
): Confirmation {
  const award = detail.award && isLiveAward(detail.award.state) ? detail.award : null
  const basis = `This rests on ${review.reviewer_name}'s recommendation: ${recommendations[review.recommendation].label.toLowerCase()}.`
  if (outcome === 'APPROVED') {
    return {
      title: `Approve ${detail.graduate_name}'s application?`,
      consequence: `${basis} The graduate is told that the application is approved. ${approvalMeans(detail.award)}`,
      confirm: 'Approve application',
      permanent: false,
    }
  }
  return {
    title: `Decline ${detail.graduate_name}'s application?`,
    consequence: `${basis} The graduate is told that the application is not approved.${award ? ` Its award is cancelled. ${NO_SECOND_AWARD}` : ''}`,
    confirm: 'Decline application',
    permanent: award !== null,
  }
}

export function reconsiderConfirmation(action: ReconsiderationAwardAction, hasLiveAward: boolean): Confirmation {
  const reopens = 'Earlier recommendations stop counting, so reviewers must recommend again before a new decision.'
  if (!hasLiveAward) return { title: 'Reopen this decision?', consequence: reopens, confirm: 'Reopen decision', permanent: false }
  return action === 'HOLD'
    ? { title: 'Reopen this decision?', consequence: `${reopens} The award is on hold until then.`, confirm: 'Reopen decision', permanent: false }
    : { title: 'Reopen and cancel the award?', consequence: `${reopens} The award is cancelled now. ${NO_SECOND_AWARD}`, confirm: 'Reopen and cancel award', permanent: true }
}

// --- The graduate's own pages

export const portalWithdrawalConsequence = ({ cycle_label, award }: { cycle_label: string; award: AwardStanding }) =>
  `This is permanent. A withdrawn application cannot be reopened, and you cannot start another one in ${cycle_label}.${
    award && isLiveAward(award.state) ? ' Your award is cancelled too, and this application can never be given another.' : ''
  }`

const WITH_GRADUATE: readonly PortalState[] = ['DRAFT', 'NEEDS_INFORMATION']
const FINISHED: readonly PortalState[] = ['APPROVED', 'DECLINED', 'WITHDRAWN']

export const isWithGraduate = (state: PortalState) => WITH_GRADUATE.includes(state)
export const canWithdraw = (state: PortalState) => !FINISHED.includes(state)

/** Open cycles this graduate has not applied to yet. */
export const cyclesToApplyTo = <C extends { id: string }>(openCycles: readonly C[], applications: readonly { cycle_id: string }[]): C[] => {
  const taken = new Set(applications.map((application) => application.cycle_id))
  return openCycles.filter((cycle) => !taken.has(cycle.id))
}
