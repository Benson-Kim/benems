import { describe, expect, it } from 'vitest'
import {
  assignReviewer,
  awardState,
  changeAward,
  decide,
  newCase,
  recommend,
  reconsider,
  revise,
  ScholarshipRuleError,
  submit,
  type ScholarshipCase,
} from './scholarshipCase'

const AT = '2026-11-10T10:00:00Z'

function makeBase(): ScholarshipCase {
  return newCase({ graduateId: 'BEN-2022-000201', cycle: 'PSS 2025', course: 'BSc Nursing, KMTC' }, 'Grace Njeri', AT)
}

describe('scholarshipCase state machine', () => {
  it('preserves Needs Information state when assigning a reviewer and rejects blank reviewer names', () => {
    const waiting: ScholarshipCase = { ...makeBase(), state: 'Needs Information' }
    expect(() => assignReviewer(waiting, '   ')).toThrow(ScholarshipRuleError)

    const assigned = assignReviewer(waiting, '  Esther Mwangi  ')
    expect(assigned.state).toBe('Needs Information')
    expect(assigned.reviewers).toEqual(['Esther Mwangi'])

    // Deduplicates trimmed name case-insensitively
    expect(assignReviewer(assigned, 'Esther Mwangi').reviewers).toEqual(['Esther Mwangi'])
    expect(assignReviewer(assigned, 'esther mwangi').reviewers).toEqual(['Esther Mwangi'])
  })

  it('reopens to Submitted instead of Under Review when reconsidering a case with no reviewers', () => {
    const decidedNoReviewers: ScholarshipCase = {
      ...makeBase(),
      state: 'Declined',
      decisions: [{ by: 'Grace Wanjiku', revision: 1, outcome: 'Declined', reason: 'Incomplete', at: AT }],
    }
    const reopened = reconsider(decidedNoReviewers, 'Grace Wanjiku', '  New transcript received  ', AT)
    expect(reopened.state).toBe('Submitted')
    expect(reopened.revisions.at(-1)?.summary).toBe('Reconsideration: New transcript received')
  })

  it('restores reconsideration holds on re-approval but preserves pre-existing manual holds', () => {
    // 1. Standard flow: Approved -> Active -> Reconsider (places Under reconsideration hold) -> Re-approved -> Active
    let c = submit(makeBase())
    c = assignReviewer(c, 'Daniel Otieno')
    c = recommend(c, 'Daniel Otieno', 'Award', 'Strong record', AT)
    c = decide(c, 'Grace Wanjiku', 'Approved', '  Meets criteria  ', AT)
    expect(c.decisions.at(-1)?.reason).toBe('Meets criteria')
    expect(awardState(c)).toBe('Pending Activation')

    c = changeAward(c, 'Active', 'Grace Wanjiku', '  Enrolled  ', AT)
    expect(c.awardHistory.at(-1)?.reason).toBe('Enrolled')
    expect(awardState(c)).toBe('Active')

    c = reconsider(c, 'Grace Wanjiku', 'Verify fee structure', AT)
    expect(c.state).toBe('Under Review')
    expect(awardState(c)).toBe('On Hold')
    expect(c.awardHistory.at(-1)?.reason).toBe('Under reconsideration')

    c = recommend(c, 'Daniel Otieno', 'Award', 'Verified', AT)
    c = decide(c, 'Grace Wanjiku', 'Approved', 'Confirmed', AT)
    expect(awardState(c)).toBe('Active')

    // 2. Manual administrative hold BEFORE reconsideration must NOT be lifted on re-approval
    c = changeAward(c, 'On Hold', 'Grace Wanjiku', 'Pending disciplinary review', AT)
    expect(awardState(c)).toBe('On Hold')

    c = reconsider(c, 'Grace Wanjiku', 'Audit academic standing', AT)
    // Already On Hold manually, so reconsider does not append a second hold
    expect(c.awardHistory.at(-1)?.reason).toBe('Pending disciplinary review')

    c = recommend(c, 'Daniel Otieno', 'Award', 'Academic standing OK', AT)
    c = decide(c, 'Grace Wanjiku', 'Approved', 'Re-approved academically', AT)
    expect(awardState(c)).toBe('On Hold')
    expect(c.awardHistory.at(-1)?.reason).toBe('Pending disciplinary review')
  })

  it('enforces separation of duties between reviewer and approver on the same revision', () => {
    let c = submit(makeBase())
    c = assignReviewer(c, 'Daniel Otieno')
    c = recommend(c, 'Daniel Otieno', 'Award', 'Recommended', AT)
    expect(c.state).toBe('Decision Ready')
    expect(() => decide(c, 'daniel otieno', 'Approved', 'Self-approving', AT)).toThrow(ScholarshipRuleError)

    // Duplicate recommendation with different casing is rejected
    expect(() => recommend(c, 'daniel otieno', 'Award', 'Second vote', AT)).toThrow(ScholarshipRuleError)

    // Blank revision summary is rejected
    expect(() => revise(c, 'Grace Wanjiku', '   ', true, AT)).toThrow(ScholarshipRuleError)

    // Material revision invalidates prior recommendations and moves back to Under Review
    c = revise(c, 'Grace Wanjiku', 'Updated tuition', true, AT)
    expect(c.state).toBe('Under Review')
  })

  it('keeps Decision Ready decidable after a non-material revision (no deadlock)', () => {
    let c = submit(makeBase())
    c = assignReviewer(c, 'Daniel Otieno')
    c = recommend(c, 'Daniel Otieno', 'Award', 'Strong record', AT)
    expect(c.state).toBe('Decision Ready')

    c = revise(c, 'Grace Wanjiku', 'Fixed spelling in course name', false, AT)
    expect(c.state).toBe('Decision Ready')

    c = decide(c, 'Grace Wanjiku', 'Approved', 'Meets all criteria', AT)
    expect(c.state).toBe('Approved')
    expect(awardState(c)).toBe('Pending Activation')
  })

  it('blocks award state bypasses, completed-award reconsideration, and blank actors', () => {
    let c = submit(makeBase())
    c = assignReviewer(c, 'Daniel Otieno')
    c = recommend(c, 'Daniel Otieno', 'Award', 'Recommended', AT)

    // Blank approver rejected
    expect(() => decide(c, '   ', 'Approved', 'Valid reason', AT)).toThrow(ScholarshipRuleError)

    c = decide(c, 'Grace Wanjiku', 'Approved', 'Approved', AT)
    expect(awardState(c)).toBe('Pending Activation')

    // Pending Activation -> On Hold -> Completed must be blocked (never activated)
    c = changeAward(c, 'On Hold', 'Grace Wanjiku', 'Waiting on admission letter', AT)
    expect(() => changeAward(c, 'Completed', 'Grace Wanjiku', 'Bypass attempt', AT)).toThrow(ScholarshipRuleError)

    // Can return to Pending Activation before ever becoming Active
    c = changeAward(c, 'Pending Activation', 'Grace Wanjiku', 'Letter received', AT)
    c = changeAward(c, 'Active', 'Grace Wanjiku', 'Disbursed', AT)

    // Once Active, cannot return to Pending Activation via On Hold
    c = changeAward(c, 'On Hold', 'Grace Wanjiku', 'Temporary pause', AT)
    expect(() => changeAward(c, 'Pending Activation', 'Grace Wanjiku', 'Invalid rewind', AT)).toThrow(ScholarshipRuleError)

    // Completed award cannot be reconsidered
    c = changeAward(c, 'Completed', 'Grace Wanjiku', 'Graduated', AT)
    expect(() => reconsider(c, 'Grace Wanjiku', 'Re-open completed award', AT)).toThrow(ScholarshipRuleError)
  })
})
