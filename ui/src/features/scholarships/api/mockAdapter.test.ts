import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authApi } from '@/lib/authApi'
import { beneficiaryStore } from '@/lib/beneficiaryList'
import { StepUpRequiredError, UserFacingError } from '@/lib/errors'
import type { DutyScope } from '@/lib/missionTypes'
import { resetMockData } from '@/lib/mockStore'
import { setViewAs, signInSession } from '@/lib/session'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import { teamMemberStore } from '@/lib/teamMembers'
import { stubMemoryStorage } from '@/lib/testStorage'
import { portalChangeOf } from '../model/validation'
import { applicationCount, createMockStaffApi, mockPortalApi } from './mockAdapter'
import { ownerOnly } from './portalApi'
import type { ApplicationQuery } from './types'

const staff = createMockStaffApi({ decisionsEnabled: true })
const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const everything: ApplicationQuery = { search: '', cycleId: '', state: '', sort: 'reference_code' }
const DRAFT_OWNER = 'KH-0430'
const DRAFT = 'APP-25-007'
const WAITING = 'APP-25-004'

let nextKey = 0
const key = () => `key-${++nextKey}`

const as = (role: string, scope: DutyScope[] = org) => setViewAs({ role, scope })
const signIn = (memberId: string, role: string, name = memberId) => signInSession({ memberId, name, initials: 'XX', role, scope: org })
const confirmItIsMe = () => authApi.verifyStepUp({ kind: 'totp', code: '123456' })

function signInGraduate(graduateId: string, grantExpiresAt: string | null = null) {
  const member = teamMemberStore.get('TM-04')
  if (!member) throw new Error('TM-04 missing from the seed')
  if (member.graduateId !== graduateId) teamMemberStore.update('TM-04', member.version, { graduateId })
  signInSession({ memberId: 'TM-04', name: 'Signed In Graduate', initials: 'SG', role: 'Graduate', scope: [], grantExpiresAt })
}

const versionOf = async (id: string) => (await staff.getApplication(id)).version

/** Two reviewers assigned to a waiting case, each having recommended an award. */
async function readyCase(id = WAITING) {
  as('System Admin')
  for (const reviewer_id of ['VOL-002', 'VOL-003']) {
    await staff.changeAssignment(id, { action: 'ASSIGN', reviewer_id }, { key: key(), version: await versionOf(id) })
  }
  for (const reviewer of ['VOL-002', 'VOL-003']) {
    signIn(reviewer, 'Scholarship reviewer')
    const detail = await staff.getApplication(id)
    await staff.submitReview(
      detail.viewer.assignment_id ?? '',
      { recommendation: 'AWARD', rationale: 'Clear need.', case_revision: detail.current_revision, expected_application_version: detail.version },
      { key: key(), version: detail.viewer.assignment_version ?? 0 },
    )
  }
  signIn('VOL-004', 'System Admin')
}

async function decide(id = WAITING, outcome: 'APPROVED' | 'DECLINED' = 'APPROVED') {
  await confirmItIsMe()
  const detail = await staff.getApplication(id)
  return staff.recordDecision(
    id,
    { outcome, reason: 'Panel agreed.', case_revision: detail.current_revision, supporting_review_id: detail.reviews.find((r) => r.is_current)?.id ?? '' },
    { key: key(), version: detail.version },
  )
}

async function awardOf(id = WAITING) {
  const award = (await staff.getApplication(id)).award
  if (!award) throw new Error('No award on this case')
  return staff.getAward(award.id)
}

const terms = { starts_on: '2026-09-01', ends_on: '2027-08-31', amount_minor: 100_00, currency: 'KES' as const, conditions: 'Keep passing.' }

beforeEach(() => {
  stubMemoryStorage()
  setViewAs(null)
  resetMockData()
  authApi.clearStepUp()
})

afterEach(() => {
  setViewAs(null)
  vi.unstubAllGlobals()
})

describe('who can open an application', () => {
  it('shows a School liaison none of them', async () => {
    as('School liaison')
    await expect(staff.getApplication(WAITING)).rejects.toThrow()
    expect((await staff.listApplications(everything, null)).items).toEqual([])
  })

  it('lists only applicants at the schools a school-scoped reader holds', async () => {
    as('System Admin')
    const all = (await staff.listApplications(everything, null)).items
    const schoolOf = (id: string) => beneficiaryStore.get(id)?.school ?? ''
    const target = schoolOf(all[0].graduate_id)
    const elsewhere = all.filter((row) => schoolOf(row.graduate_id) !== target)
    expect(elsewhere.length).toBeGreaterThan(0)

    as('Scholarship coordinator', [{ kind: 'SCHOOL', schoolName: target }])
    const scoped = (await staff.listApplications(everything, null)).items
    expect(scoped.length).toBeGreaterThan(0)
    expect(scoped.every((row) => schoolOf(row.graduate_id) === target)).toBe(true)
    for (const row of elsewhere) expect(applicationCount(row.graduate_id)).toBe(0)
  })

  it('refuses a change on scope instead of revealing the application in a conflict', async () => {
    as('Scholarship coordinator', [{ kind: 'SCHOOL', schoolName: 'Kaaga Boys' }])
    const attempt = staff.changeAssignment('APP-25-001', { action: 'ASSIGN', reviewer_id: 'VOL-002' }, { key: key(), version: 999 })
    await expect(attempt).rejects.toThrow(/outside your assigned operational scope/)
    await expect(attempt).rejects.not.toBeInstanceOf(ConflictError)
  })

  it('shows a reviewer only their own cases, and no colleague’s recommendation before their own', async () => {
    await readyCase()
    signIn('VOL-002', 'Scholarship reviewer')
    expect((await staff.listApplications(everything, null)).items.map((row) => row.id)).toEqual([WAITING])
    const detail = await staff.getApplication(WAITING)
    expect(detail.reviews.map((r) => r.reviewer_id)).toEqual(['VOL-002'])
    expect(detail.assignments.map((a) => a.reviewer_id)).toEqual(['VOL-002'])
    expect(detail.award).toBeNull()
    await expect(staff.listDecisions(WAITING)).rejects.toThrow(UserFacingError)
  })

  it('closes the case to someone who declares a conflict, and stops their recommendation counting', async () => {
    await readyCase()
    signIn('VOL-002', 'Scholarship reviewer')
    await staff.stepAway(WAITING, 'We are related', { key: key(), version: await versionOf(WAITING) })
    await expect(staff.getApplication(WAITING)).rejects.toBeInstanceOf(NotFoundError)
    signIn('VOL-004', 'System Admin')
    const detail = await staff.getApplication(WAITING)
    expect(detail.state).toBe('UNDER_REVIEW')
    expect(detail.reviews.find((r) => r.reviewer_id === 'VOL-002')?.is_current).toBe(false)
    expect((await staff.listAssignments(WAITING)).eligible_reviewers.some((p) => p.user_id === 'VOL-002')).toBe(false)
  })
})

describe('deciding', () => {
  it('waits for a step-up check and for the policy', async () => {
    await readyCase()
    const detail = await staff.getApplication(WAITING)
    const input = { outcome: 'APPROVED' as const, reason: 'Panel agreed.', case_revision: 1, supporting_review_id: detail.reviews[0].id }
    await expect(staff.recordDecision(WAITING, input, { key: key(), version: detail.version })).rejects.toBeInstanceOf(StepUpRequiredError)
    await confirmItIsMe()
    const held = createMockStaffApi({ decisionsEnabled: false })
    expect((await held.getSummary()).decisions_enabled).toBe(false)
    await expect(held.recordDecision(WAITING, input, { key: key(), version: detail.version })).rejects.toMatchObject({ code: 'policy_ratification_required' })
    expect((await staff.getApplication(WAITING)).state).toBe('DECISION_READY')
  })

  it('refuses an approver who reviewed the case', async () => {
    await readyCase()
    signIn('VOL-002', 'System Admin')
    await expect(decide()).rejects.toThrow(/another approver must decide/)
  })

  it.each([true, false])('refuses a change that changes nothing, so recommendations still count (declared material: %s)', async (is_material) => {
    await readyCase()
    const { course_label, version } = await staff.getApplication(WAITING)
    for (const change of [{}, { course_label }]) {
      await expect(staff.reviseApplication(WAITING, { ...change, summary: 'Nothing new', is_material }, { key: key(), version })).rejects.toThrow()
    }
    expect(await staff.getApplication(WAITING)).toMatchObject({ state: 'DECISION_READY', version, current_material_revision: 1 })
    await expect(decide()).resolves.toMatchObject({ application_state: 'APPROVED' })
  })

  it('asks reviewers again once information is recorded, unless it is declared small', async () => {
    for (const [declared, state] of [[{}, 'UNDER_REVIEW'], [{ is_material: false }, 'DECISION_READY']] as const) {
      resetMockData()
      await readyCase()
      await staff.moveApplication(WAITING, { action: 'REQUEST_INFORMATION', reason: 'Fee statement' }, { key: key(), version: await versionOf(WAITING) })
      const recorded = await staff.moveApplication(WAITING, { action: 'RECORD_INFORMATION', reason: 'Received', ...declared }, { key: key(), version: await versionOf(WAITING) })
      expect(recorded.state).toBe(state)
    }
  })

  it('never lets a manager assign themselves', async () => {
    signIn('VOL-002', 'System Admin')
    const offered = (await staff.listAssignments(WAITING)).eligible_reviewers.map((person) => person.user_id)
    expect(offered).toContain('VOL-003')
    expect(offered).not.toContain('VOL-002')
    const version = await versionOf(WAITING)
    await expect(staff.changeAssignment(WAITING, { action: 'ASSIGN', reviewer_id: 'VOL-002' }, { key: key(), version })).rejects.toThrow()
  })

  it('asks reviewers again after a change that does', async () => {
    await readyCase()
    await staff.reviseApplication(WAITING, { course_label: 'BSc Physics', summary: 'New course' }, { key: key(), version: await versionOf(WAITING) })
    const detail = await staff.getApplication(WAITING)
    expect(detail.state).toBe('UNDER_REVIEW')
    expect(detail.reviews.every((r) => !r.is_current)).toBe(true)
  })

  it('goes back to submitted when a case with no reviewers left is reopened', async () => {
    await readyCase()
    await decide(WAITING, 'DECLINED')
    const reopened = await staff.reconsider(WAITING, { reason: 'New evidence', award_action: 'HOLD' }, { key: key(), version: await versionOf(WAITING) })
    expect(reopened.state).toBe('UNDER_REVIEW')
    for (const reviewer_id of ['VOL-002', 'VOL-003']) {
      await staff.changeAssignment(WAITING, { action: 'REMOVE', reviewer_id, reason: 'New panel' }, { key: key(), version: await versionOf(WAITING) })
    }
    expect((await staff.getApplication(WAITING)).state).toBe('SUBMITTED')
  })
})

describe('awards', () => {
  const start = async () => {
    await readyCase()
    await decide()
    await staff.createAward(WAITING, terms, 'Approved by the panel', { key: key(), version: await versionOf(WAITING) })
  }
  const move = async (action: 'ACTIVATE' | 'HOLD' | 'RESUME' | 'COMPLETE' | 'CANCEL') => {
    const award = await awardOf()
    return staff.moveAward(award.id, action, 'Panel request', { key: key(), version: award.version })
  }
  const approveAgain = async () => {
    for (const reviewer of ['VOL-002', 'VOL-003']) {
      signIn(reviewer, 'Scholarship reviewer')
      const detail = await staff.getApplication(WAITING)
      await staff.submitReview(
        detail.viewer.assignment_id ?? '',
        { recommendation: 'AWARD', rationale: 'Still clear.', case_revision: detail.current_revision, expected_application_version: detail.version },
        { key: key(), version: detail.viewer.assignment_version ?? 0 },
      )
    }
    signIn('VOL-004', 'System Admin')
    await decide()
  }
  const reconsider = async () =>
    staff.reconsider(WAITING, { reason: 'New evidence', award_action: 'HOLD' }, { key: key(), version: await versionOf(WAITING) })

  it('releases a reconsideration hold on approval, and leaves a manual one alone', async () => {
    await start()
    await move('ACTIVATE')
    await reconsider()
    expect(await awardOf()).toMatchObject({ state: 'ON_HOLD', hold_kind: 'RECONSIDERATION' })
    await approveAgain()
    expect((await awardOf()).state).toBe('ACTIVE')

    await move('HOLD')
    await reconsider()
    await approveAgain()
    expect(await awardOf()).toMatchObject({ state: 'ON_HOLD', hold_kind: 'MANUAL' })
  })

  it('refuses steps that skip a state, a second award, and reopening a completed one', async () => {
    await start()
    await expect(move('COMPLETE')).rejects.toThrow(/cannot take the step/)
    await expect(staff.createAward(WAITING, terms, 'Another one', { key: key(), version: await versionOf(WAITING) })).rejects.toThrow(/already has an award/)
    await move('ACTIVATE')
    const award = await awardOf()
    await expect(staff.updateAward(award.id, { amount_minor: 5 }, { key: key(), version: award.version })).rejects.toThrow(/amount is fixed/)
    await move('COMPLETE')
    await expect(reconsider()).rejects.toThrow(/completed award/)
  })

  it('needs dates and conditions before activation', async () => {
    await readyCase()
    await decide()
    await staff.createAward(WAITING, { ...terms, starts_on: null }, 'Dates to follow', { key: key(), version: await versionOf(WAITING) })
    await expect(move('ACTIVATE')).rejects.toThrow(/start date/)
  })
})

describe('saving once', () => {
  it('answers a retry with the first result instead of saving again', async () => {
    as('System Admin')
    const options = { key: key(), version: await versionOf(WAITING) }
    const change = { action: 'ASSIGN' as const, reviewer_id: 'VOL-002' }
    const first = await staff.changeAssignment(WAITING, change, options)
    await expect(staff.changeAssignment(WAITING, change, options)).resolves.toEqual(first)
    expect((await staff.getApplication(WAITING)).assignments).toHaveLength(1)
  })

  it('forgets the answers when the demo data is reset', async () => {
    as('System Admin')
    const options = { key: key(), version: await versionOf(WAITING) }
    await staff.changeAssignment(WAITING, { action: 'ASSIGN', reviewer_id: 'VOL-002' }, options)
    resetMockData()
    await staff.changeAssignment(WAITING, { action: 'ASSIGN', reviewer_id: 'VOL-002' }, options)
    expect((await staff.getApplication(WAITING)).assignments).toHaveLength(1)
  })

  it('refuses a change made against an older version', async () => {
    as('System Admin')
    await expect(staff.reviseApplication(WAITING, { summary: 'Late change' }, { key: key(), version: 0 })).rejects.toBeInstanceOf(ConflictError)
  })
})

describe('the graduate’s own page', () => {
  const portal = ownerOnly(mockPortalApi)
  const own = { graduateId: DRAFT_OWNER, isPreview: false }

  it('refuses every write from a staff previewer, in the adapter as well as the guard', async () => {
    as('Scholarship coordinator')
    for (const api of [portal, mockPortalApi]) {
      const access = { graduateId: DRAFT_OWNER, isPreview: api === portal }
      await expect(api.start(access, { cycle_id: 'PSS-2025', course_label: 'BSc Nursing' }, { key: key() })).rejects.toThrow(/read-only/)
      await expect(api.revise(access, DRAFT, { summary: 'Fixed campus' }, { key: key(), version: 1 })).rejects.toThrow(/read-only/)
      await expect(api.move(access, DRAFT, { action: 'SUBMIT' }, { key: key(), version: 1 })).rejects.toThrow(/read-only/)
      await expect(api.move(access, DRAFT, { action: 'WITHDRAW', reason: 'No longer needed' }, { key: key(), version: 1 })).rejects.toThrow(/read-only/)
    }
    await expect(portal.listMine(DRAFT_OWNER, null)).resolves.toMatchObject({ is_preview: true })
  })

  it('records the signed-in person as the author of a change', async () => {
    signInGraduate(DRAFT_OWNER)
    const draft = await portal.getMine(DRAFT)
    await portal.revise(own, DRAFT, { summary: 'Corrected campus', is_material: true }, { key: key(), version: draft.version })
    as('System Admin')
    expect((await staff.getApplication(DRAFT)).revisions[0]).toMatchObject({ created_by_name: 'Signed In Graduate', summary: 'Corrected campus' })
  })

  it('refuses a note that changes nothing, as the server does', async () => {
    signInGraduate(DRAFT_OWNER)
    const draft = await portal.getMine(DRAFT)
    await expect(portal.revise(own, DRAFT, { summary: 'Hello' }, { key: key(), version: draft.version })).rejects.toThrow('Send at least one field to change.')
    const { course_label, version } = await portal.getMine(DRAFT)
    await expect(portal.revise(own, DRAFT, portalChangeOf(course_label, { course: course_label, note: 'My fee statement is attached' }), { key: key(), version })).resolves.toMatchObject({
      current_revision: draft.current_revision + 1,
    })
  })

  it('refuses a graduate whose grant has expired', async () => {
    signInGraduate(DRAFT_OWNER, '2020-01-01T00:00:00Z')
    await expect(portal.start(own, { cycle_id: 'PSS-2025', course_label: 'BSc Nursing' }, { key: key() })).rejects.toThrow(/grant has expired/)
  })

  it('takes one application per cycle, and none for a closed cycle', async () => {
    signInGraduate(DRAFT_OWNER)
    await expect(portal.start(own, { cycle_id: 'PSS-2025', course_label: 'BSc Nursing' }, { key: key() })).rejects.toMatchObject({ code: 'duplicate_application' })
    await expect(portal.start(own, { cycle_id: 'PSS-2024', course_label: 'BSc Nursing' }, { key: key() })).rejects.toMatchObject({ code: 'cycle_closed' })
  })

  it('is empty for an account that is linked to nobody', async () => {
    signInGraduate('KH-0301')
    await expect(portal.listMine('', null)).resolves.toMatchObject({ items: [], graduates: [], is_preview: true })
  })

  it('never opens another graduate’s application', async () => {
    signInGraduate(DRAFT_OWNER)
    await expect(portal.getMine('APP-25-001')).rejects.toThrow(/your own/)
    await expect(portal.listMine('KH-0412', null)).rejects.toThrow(/your own/)
  })

  it('carries nothing about reviewers, reasons or decisions, and hides that a case is ready', async () => {
    await readyCase()
    signInGraduate('KH-0397')
    const { state, ...rest } = await portal.getMine(WAITING)
    expect(state).toBe('UNDER_REVIEW')
    const text = JSON.stringify(rest)
    for (const secret of ['VOL-00', 'Clear need', 'review', 'decision', 'evidence', 'hold_kind']) expect(text.toLowerCase()).not.toContain(secret.toLowerCase())
  })

  it('shows an award’s steps without who took them or why', async () => {
    signInGraduate('KH-0350')
    const { items } = await portal.awardHistory('APP-24-013', null)
    expect(items.map((step) => step.action)).toEqual(['CREATE', 'ACTIVATE', 'HOLD'])
    for (const step of items) expect(Object.keys(step).sort()).toEqual(['action', 'at', 'sequence', 'state'])
  })
})
