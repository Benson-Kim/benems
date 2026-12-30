import { describe, expect, it } from 'vitest'
import type { ApplicationDetail } from '../api/types'
import { aCase, anAward, aReview } from '../testCases'
import { APPLICATION_STATES, AWARD_STATES, type ApplicationState, type AwardState } from './enums'
import {
  amountIsFixed,
  assignOffer,
  awardAmount,
  awardCommands,
  awardConfirmations,
  canCreateAward,
  canEditChecklist,
  canRemoveReviewer,
  canWithdraw,
  caseCommands,
  choiceOn,
  cycleConfirmation,
  cyclesToApplyTo,
  decideOffer,
  decisionConfirmation,
  isWithGraduate,
  missingForActivation,
  noReviewsMessage,
  openQuestionNotice,
  POLICY_HOLD,
  policyNotice,
  portalWithdrawalConsequence,
  recommendOffer,
  reconsiderChoices,
  reconsiderConfirmation,
  reconsiderOffer,
  REVIEWED_IT,
  supportingChoice,
  withdrawalConsequence,
} from './viewModels'

const manager = { can_manage: true }

describe('final decisions wait for the policy', () => {
  it('shows the hold only while the server says decisions are off', () => {
    expect(policyNotice(false)).toBe(POLICY_HOLD)
    expect(policyNotice(true)).toBeNull()
  })

  it('refuses the decision with the same reason', () => {
    expect(decideOffer(aCase({ decisions_enabled: false }))).toEqual({ allowed: false, refusal: POLICY_HOLD })
    expect(decideOffer(aCase()).allowed).toBe(true)
  })
})

describe('separating reviewers from approvers', () => {
  it('refuses the decision to someone who reviewed the case, whatever else holds', () => {
    expect(decideOffer(aCase({}, { reviewed_this_case: true }))).toEqual({ allowed: false, refusal: REVIEWED_IT })
    expect(decideOffer(aCase({ decisions_enabled: false }, { reviewed_this_case: true })).refusal).toBe(REVIEWED_IT)
  })

  it('compares permanent ids, so two people with one name are told apart', () => {
    const detail = aCase({ state: 'UNDER_REVIEW', reviews: [aReview({ reviewer_id: 'someone-else' })] }, { can_recommend: true, assignment_id: 'a', assignment_version: 1 })
    expect(recommendOffer(detail, 'user-reviewer').allowed).toBe(true)
    expect(recommendOffer(detail, 'someone-else').allowed).toBe(false)
  })

  it('never offers a reviewer their own removal', () => {
    const detail = aCase({ state: 'UNDER_REVIEW' }, manager)
    expect(canRemoveReviewer(detail, 'user-reviewer', 'user-reviewer')).toBe(false)
    expect(canRemoveReviewer(detail, 'user-reviewer', 'user-manager')).toBe(true)
  })
})

describe('deciding', () => {
  it('waits for an open question, and says when nobody can settle it', () => {
    expect(decideOffer(aCase({ open_question: 'waiting' }))).toMatchObject({ allowed: false, refusal: expect.stringContaining('open question') })
    expect(openQuestionNotice(aCase())).toBeNull()
    expect(openQuestionNotice(aCase({ open_question: 'waiting' }))).not.toMatch(/Nobody/)
    expect(openQuestionNotice(aCase({ open_question: 'nobody_can_settle' }))).toMatch(/Nobody can settle it now/)
  })

  it('needs an approver, a ready case and a current recommendation', () => {
    expect(decideOffer(aCase({}, { can_decide: false })).refusal).toMatch(/Only a scholarship approver/)
    const reviewing = aCase({ state: 'UNDER_REVIEW' })
    expect(decideOffer(reviewing).refusal).toBe('A decision needs more current recommendations.')
    const checklist = [...reviewing.checklist, { ...reviewing.checklist[0], item_key: 'offer_letter', status: 'RECEIVED' as const }]
    expect(decideOffer({ ...reviewing, checklist }).refusal).toMatch(/verified or waived: Offer letter\.$/)
    expect(decideOffer(aCase({ reviews: [aReview({ is_current: false })] })).allowed).toBe(false)
  })

  it('says nothing about decisions where one has no place', () => {
    for (const state of ['DRAFT', 'APPROVED', 'DECLINED', 'WITHDRAWN'] as const) {
      expect(decideOffer(aCase({ state }))).toEqual({ allowed: false, refusal: null })
    }
  })
})

describe('recommending', () => {
  const reviewer = { can_recommend: true, assignment_id: 'assignment-1', assignment_version: 2 }

  it('stays locked until a change that makes earlier recommendations stop counting', () => {
    expect(recommendOffer(aCase({}, reviewer), 'user-reviewer').refusal).toMatch(/recorded and locked/)
    expect(recommendOffer(aCase({ state: 'UNDER_REVIEW', current_revision: 2 }, reviewer), 'user-reviewer').allowed).toBe(false)
    expect(recommendOffer(aCase({ state: 'UNDER_REVIEW', current_revision: 2, current_material_revision: 2 }, reviewer), 'user-reviewer').allowed).toBe(true)
  })

  it('is offered only to an assigned reviewer, and only while the case is in review', () => {
    expect(recommendOffer(aCase(), 'user-reviewer')).toEqual({ allowed: false, refusal: null })
    expect(recommendOffer(aCase({ state: 'NEEDS_INFORMATION', reviews: [] }, reviewer), 'user-reviewer').refusal).toMatch(/not open for recommendations/)
  })
})

describe('steps staff can take', () => {
  const commandsIn = (state: ApplicationState) => caseCommands(aCase({ state }, manager))

  it('offers exactly what each state allows', () => {
    expect(Object.fromEntries(APPLICATION_STATES.map((state) => [state, commandsIn(state)]))).toEqual({
      DRAFT: ['WITHDRAW'],
      SUBMITTED: ['REQUEST_INFORMATION', 'WITHDRAW'],
      UNDER_REVIEW: ['REQUEST_INFORMATION', 'WITHDRAW'],
      NEEDS_INFORMATION: ['RECORD_INFORMATION', 'WITHDRAW'],
      DECISION_READY: ['REQUEST_INFORMATION', 'WITHDRAW'],
      APPROVED: [],
      DECLINED: [],
      WITHDRAWN: [],
    })
  })

  it('offers nothing to someone who cannot manage applications', () => {
    const detail = aCase({ state: 'SUBMITTED' })
    expect(caseCommands(detail)).toEqual([])
    expect(assignOffer(detail).allowed).toBe(false)
    expect(canEditChecklist(detail)).toBe(false)
    expect(canCreateAward(aCase({ state: 'APPROVED' }))).toBe(false)
  })
})

describe('reconsidering', () => {
  it('is refused once the award is completed, and to anyone but an approver', () => {
    const completed = { id: 'award-1', state: 'COMPLETED' as const, version: 3 }
    expect(reconsiderOffer(aCase({ state: 'APPROVED', award: completed })).refusal).toMatch(/completed award/)
    expect(reconsiderOffer(aCase({ state: 'APPROVED' }, { can_reconsider: false })).refusal).toMatch(/Only a scholarship approver/)
    expect(reconsiderOffer(aCase({ state: 'DECLINED' })).allowed).toBe(true)
    expect(reconsiderOffer(aCase())).toEqual({ allowed: false, refusal: null })
  })

  it('asks what happens to the award only when there is a live one', () => {
    expect(reconsiderChoices(null)).toEqual([])
    expect(reconsiderChoices({ id: 'a', state: 'CANCELLED', version: 1 })).toEqual([])
    expect(reconsiderChoices({ id: 'a', state: 'ACTIVE', version: 1 })).toEqual(['HOLD', 'CANCEL'])
  })
})

describe('awards', () => {
  it('offers only the steps the server would take', () => {
    const offered = (applicationState: ApplicationState, holdKind: '' | 'MANUAL' | 'RECONSIDERATION' = '') =>
      Object.fromEntries(AWARD_STATES.map((state) => [state, awardCommands(state, state === 'ON_HOLD' ? holdKind : '', applicationState)]))
    expect(offered('APPROVED', 'MANUAL')).toEqual({
      PENDING_ACTIVATION: ['ACTIVATE', 'HOLD', 'CANCEL'],
      ACTIVE: ['HOLD', 'COMPLETE', 'CANCEL'],
      ON_HOLD: ['RESUME', 'CANCEL'],
      COMPLETED: [],
      CANCELLED: [],
    })
    expect(offered('UNDER_REVIEW', 'RECONSIDERATION').ON_HOLD).toEqual(['CANCEL'])
    expect(offered('UNDER_REVIEW').ACTIVE).toEqual(['HOLD', 'CANCEL'])
  })

  it('names what is missing before activation and fixes the amount after it', () => {
    expect(missingForActivation({ starts_on: null, ends_on: '2027-08-31', conditions: ' ' })).toEqual(['a start date', 'the conditions'])
    expect(amountIsFixed(anAward())).toBe(true)
    expect(amountIsFixed(anAward({ activated_at: null }))).toBe(false)
  })

  it('writes the amount from its smallest unit', () => {
    expect(awardAmount(anAward())).toBe('KES 45,000.50')
    expect(awardAmount({ amount_minor: null, currency: '' })).toBe('Not set')
  })
})

describe('confirmations name the consequence', () => {
  const live = { id: 'award-1', state: 'ON_HOLD' as const, version: 2 }

  it('warns that an award cannot be replaced whenever one would end', () => {
    for (const confirmation of [
      awardConfirmations.CANCEL,
      awardConfirmations.COMPLETE,
      decisionConfirmation('DECLINED', aCase({ award: live }), aReview()),
      reconsiderConfirmation('CANCEL', true),
    ]) {
      expect(confirmation.consequence).toMatch(/never be given another award/)
      expect(confirmation.permanent).toBe(true)
    }
  })

  it('does not claim an effect on an award that is not there', () => {
    expect(decisionConfirmation('DECLINED', aCase(), aReview({ recommendation: 'DECLINE' })).consequence).not.toMatch(/award/)
    expect(reconsiderConfirmation('CANCEL', false).consequence).not.toMatch(/award/)
  })

  it('promises a new award only to a case that never had one', () => {
    const approving = (award: typeof live | null, state: AwardState = live.state) =>
      decisionConfirmation('APPROVED', aCase({ award: award && { ...award, state } }), aReview()).consequence
    expect(approving(null)).toMatch(/An award can then be created/)
    expect(approving(live)).toMatch(/is released/)
    expect(approving(live, 'CANCELLED')).toMatch(/has ended, and it can never be given another/)
  })

  it('names the recommendation a decision rests on', () => {
    expect(decisionConfirmation('APPROVED', aCase(), aReview()).consequence).toMatch(/Rehema Test's recommendation/)
  })

  it('says that withdrawing ends a live award, to staff and to the graduate', () => {
    const portal = (award: { state: AwardState } | null) => portalWithdrawalConsequence({ cycle_label: 'PSS 2026', award })
    expect(withdrawalConsequence(live)).toMatch(/award is cancelled now/)
    expect(portal(live)).toMatch(/award is cancelled too/)
    for (const award of [null, { ...live, state: 'CANCELLED' as const }]) {
      expect(withdrawalConsequence(award)).not.toMatch(/award/)
      expect(portal(award)).not.toMatch(/award/)
    }
  })

  it('says that opening a draft cycle fixes its rules', () => {
    expect(cycleConfirmation('OPEN', { label: 'PSS 2026', state: 'DRAFT' }).consequence).toMatch(/can no longer be changed/)
    expect(cycleConfirmation('OPEN', { label: 'PSS 2026', state: 'CLOSED' }).consequence).not.toMatch(/can no longer be changed/)
  })
})

describe('a choice made before the case changed', () => {
  it('lapses with the revision it was made on', () => {
    const chosen = { value: 'APPROVED', revision: 3 }
    expect(choiceOn(chosen, 3)).toBe('APPROVED')
    expect(choiceOn(chosen, 4)).toBeNull()
    expect(choiceOn(null, 3)).toBeNull()
  })

  it('is never swapped for another recommendation', () => {
    const [first, second] = [aReview({ id: 'first' }), aReview({ id: 'second' })]
    expect(supportingChoice([first], '')).toBe(first)
    expect(supportingChoice([first, second], '')).toBeNull()
    expect(supportingChoice([first, second], 'second')).toBe(second)
    expect(supportingChoice([first], 'second')).toBeNull()
  })
})

describe('why no recommendation is listed', () => {
  const says = (viewer: Partial<ApplicationDetail['viewer']>) => noReviewsMessage(aCase({}, viewer))
  it('promises colleagues’ recommendations only to someone who will see them', () => {
    expect(says({ assignment_id: 'assignment-1' })).toMatch(/hidden until you have made your own/)
    expect(says({ assignment_id: 'assignment-1', can_view_decisions: false })).toMatch(/only your own/)
    expect(says({})).toMatch(/No recommendation is open to you/)
  })
})

describe('the graduate’s own page', () => {
  it('lets them change a draft or answer a request, and withdraw until a decision', () => {
    expect(isWithGraduate('DRAFT')).toBe(true)
    expect(isWithGraduate('NEEDS_INFORMATION')).toBe(true)
    expect(isWithGraduate('SUBMITTED')).toBe(false)
    expect(canWithdraw('UNDER_REVIEW')).toBe(true)
    for (const state of ['APPROVED', 'DECLINED', 'WITHDRAWN'] as const) expect(canWithdraw(state)).toBe(false)
  })

  it('offers only cycles they have not applied to', () => {
    expect(cyclesToApplyTo([{ id: 'a' }, { id: 'b' }], [{ cycle_id: 'a' }])).toEqual([{ id: 'b' }])
  })
})
