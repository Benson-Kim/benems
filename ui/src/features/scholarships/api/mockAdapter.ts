import { authApi } from '@/lib/authApi'
import { isServerApiMode } from '@/lib/apiMode'
import { canReadBeneficiaryVia } from '@/lib/authContext'
import { beneficiaryAuthContext, beneficiaryStore } from '@/lib/beneficiaryList'
import { orgTodayIso } from '@/lib/dates'
import { StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { graduateById } from '@/lib/graduates'
import { queueMessage, type MessageTemplate } from '@/lib/messages'
import { createMockStore, registerMockReset } from '@/lib/mockStore'
import { assertAllowed, assertGrantLive, can, type Action } from '@/lib/permissions'
import { assertPortalGraduateAccess, assertPortalGraduateWrite, isPortalGraduate, portalGraduates } from '@/lib/portal'
import { signedInUser } from '@/lib/session'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import { currentMembers, teamMemberStore } from '@/lib/teamMembers'
import type { ApplicationState, PortalState } from '../model/enums'
import { awardFormProblem, courseProblem, cycleProblem, evidenceProblem, longTextProblem, reasonProblem } from '../model/validation'
import * as rules from './mockRules'
import type { Act, CaseFields, CaseRecord, CycleRecord, DemoAward } from './mockRules'
import { caseSeeds, cycleSeeds } from './mockSeeds'
import type {
  ApplicationDetail,
  ApplicationItem,
  ApplicationReceipt,
  AssignmentReceipt,
  AwardDetail,
  AwardItem,
  AwardReceipt,
  AwardTerms,
  ChangeOptions,
  CursorPage,
  CycleReceipt,
  OpenCycle,
  PortalApi,
  PortalApplication,
  PortalReceipt,
  ScholarshipCycle,
  StaffApi,
  WriteOptions,
} from './types'

const PAGE_SIZE = 25
/** The person whose inbox receives submissions in the demo. */
const DESK = 'VOL-001'

const firstFree = (prefix: string) => (taken: ReadonlySet<string>) => {
  let n = 1
  while (taken.has(prefix + String(n).padStart(3, '0'))) n += 1
  return prefix + String(n).padStart(3, '0')
}

// Browser-only in every mode: the real server has its own endpoints for these records.
const cases = createMockStore<CaseRecord>({
  key: 'scholarshipCases',
  revision: 1,
  seed: caseSeeds(),
  nextId: firstFree('APP-25-'),
  apiStore: null,
})
const cycles = createMockStore<CycleRecord>({
  key: 'scholarshipCycles',
  revision: 1,
  seed: cycleSeeds,
  nextId: firstFree('PSS-'),
  apiStore: null,
})

// A store follows other tabs only while something listens to it. Otherwise this tab would check a change against
// its own old copy, accept it, and save over what the other tab did.
if (!isServerApiMode) for (const store of [cases, cycles]) store.subscribe(() => undefined)

const act = (): Act => ({ id: signedInUser.memberId, name: signedInUser.name, at: new Date().toISOString() })

const refresh = () => Promise.all([beneficiaryStore.refresh(), teamMemberStore.refresh()])

// --- Who may see what

const isLinked = (memberId: string, graduateId: string) => teamMemberStore.get(memberId)?.graduateId?.trim() === graduateId

const isRecused = (c: CaseRecord, memberId: string) =>
  isLinked(memberId, c.graduate_id) || c.conflicts.some((conflict) => conflict.user_id === memberId)

const readsScholarships = () => can(signedInUser, 'scholarship.view')

const isReviewerOnly = () => signedInUser.role === 'Scholarship reviewer'

const isAssigned = (c: CaseRecord, memberId: string) => c.assignments.some((a) => a.reviewer_id === memberId && a.state === 'ASSIGNED')

const staffMaySee = (c: CaseRecord) =>
  !c.archivedAt &&
  canReadBeneficiaryVia(['Education', 'Beneficiaries'], c.graduate_id) &&
  !isRecused(c, signedInUser.memberId) &&
  (!isReviewerOnly() || isAssigned(c, signedInUser.memberId))

const staffCases = () => (readsScholarships() ? cases.list().filter(staffMaySee) : [])

function staffCase(id: string): CaseRecord {
  assertGrantLive(signedInUser)
  const found = cases.get(id)
  if (!found || !readsScholarships() || !staffMaySee(found)) throw new NotFoundError('Application not found.')
  return found
}

const caseOfAssignment = (assignmentId: string) => cases.list().find((c) => c.assignments.some((a) => a.id === assignmentId))
const caseOfAward = (awardId: string) => cases.list().find((c) => c.award?.id === awardId)

/** Zero unless staff can read this graduate's records, so a list of what blocks a deletion never leaks a count. */
export const applicationCount = (graduateId: string) =>
  !isServerApiMode && canReadBeneficiaryVia(['Education', 'Beneficiaries'], graduateId)
    ? cases.list().filter((c) => !c.archivedAt && c.graduate_id === graduateId).length
    : 0

export const refreshScholarships = async () => {
  await cases.refresh()
}

// --- Writing

const replays = new Map<string, unknown>()
registerMockReset('scholarshipReplays', () => replays.clear())

/** A retry with the same key gets the first answer back, as the server does. */
async function once<T>(key: string, work: () => Promise<T>): Promise<T> {
  const mine = `${signedInUser.memberId}:${key}`
  if (replays.has(mine)) return replays.get(mine) as T
  const answer = await work()
  replays.set(mine, answer)
  return answer
}

function requireStepUp() {
  if (!authApi.hasRecentStepUp()) throw new StepUpRequiredError()
}

function check(...problems: (string | null)[]) {
  for (const problem of problems) if (problem) throw new UserFacingError(problem, { code: 'validation_failed' })
}

/** Scope is checked before the version, so a stale version never reveals an application outside it. */
function writableCase(found: CaseRecord | null | undefined, action: Action, version: number | null): CaseRecord {
  if (!found) throw new NotFoundError('Application not found.')
  assertAllowed(signedInUser, action, beneficiaryAuthContext(found.graduate_id))
  const c = staffCase(found.id)
  if (version !== null && c.version !== version) throw new ConflictError(null)
  return c
}

const cycleOf = (id: string): CycleRecord => {
  const cycle = cycles.get(id)
  if (!cycle) throw new NotFoundError('Scholarship cycle not found.')
  return cycle
}

const shownToGraduate = (state: ApplicationState): PortalState => (state === 'DECISION_READY' ? 'UNDER_REVIEW' : state)

type Notice = [recipientId: string, template: MessageTemplate]

function noticesFor(before: CaseFields, after: CaseFields): Notice[] {
  const notices: Notice[] = []
  const wasWithGraduate = before.state === 'DRAFT' || before.state === 'NEEDS_INFORMATION'
  if (wasWithGraduate && ['SUBMITTED', 'UNDER_REVIEW', 'DECISION_READY'].includes(after.state)) notices.push([DESK, 'application_submitted'])
  const assigned = new Set(before.assignments.filter((a) => a.state === 'ASSIGNED').map((a) => a.reviewer_id))
  for (const a of after.assignments) if (a.state === 'ASSIGNED' && !assigned.has(a.reviewer_id)) notices.push([a.reviewer_id, 'review_assigned'])
  if (after.state === 'DECISION_READY' && before.state !== 'DECISION_READY') notices.push([DESK, 'decision_ready'])
  if (after.decisions.length > before.decisions.length || (after.state === 'NEEDS_INFORMATION' && before.state !== after.state)) {
    notices.push([after.graduate_id, 'application_update'])
  } else if (after.award?.state !== before.award?.state) notices.push([after.graduate_id, 'award_changed'])
  return notices
}

async function save(before: CaseRecord, after: CaseFields): Promise<CaseRecord> {
  const isVisible =
    shownToGraduate(before.state) !== shownToGraduate(after.state) ||
    before.current_revision !== after.current_revision ||
    before.award !== after.award
  const saved = await cases.updateAsync(before.id, before.version, {
    ...after,
    portal_version: before.portal_version + (isVisible ? 1 : 0),
    updated_at: new Date().toISOString(),
  })
  for (const [recipientId, template] of noticesFor(before, saved)) {
    try {
      await queueMessage(recipientId, template, before.id)
    } catch {
      // The change is saved; a notice that cannot be delivered must not make it look failed.
    }
  }
  return saved
}

/** One staff change to a case: replayed by key, checked for step-up, scope and version, then saved. */
const changeCase = (
  find: () => CaseRecord | null | undefined,
  action: Action,
  options: ChangeOptions,
  step: (c: CaseRecord, needed: number, by: Act) => CaseFields,
  settings: { version?: number | null; stepUp?: boolean } = {},
) =>
  once(options.key, async () => {
    assertAllowed(signedInUser, action, { grantExpiresAt: signedInUser.grantExpiresAt })
    if (settings.stepUp) requireStepUp()
    await refresh()
    const c = writableCase(find(), action, settings.version === undefined ? options.version : settings.version)
    return save(c, step(c, cycleOf(c.cycle_id).min_required_reviews, act()))
  })

// --- What is shown

const openCycle = ({ id, label, opens_on, closes_on }: CycleRecord): OpenCycle => ({ id, label, opens_on, closes_on })

const toCycle = (cycle: CycleRecord): ScholarshipCycle => ({
  ...openCycle(cycle),
  state: cycle.state,
  min_required_reviews: cycle.min_required_reviews,
  required_checklist_keys: [...cycle.required_checklist_keys],
  owner_committee_id: null,
  score_visibility_policy: cycle.score_visibility_policy,
  active_rubric_version_id: null,
  opened_at: null,
  version: cycle.version,
  created_at: cycle.created_at,
  updated_at: cycle.updated_at,
})

const graduateName = (id: string) => graduateById(id).name

const caseSummary = (c: CaseRecord): Omit<ApplicationItem, 'is_assigned_to_me'> => ({
  id: c.id,
  reference_code: c.id,
  cycle_id: c.cycle_id,
  cycle_label: cycleOf(c.cycle_id).label,
  graduate_id: c.graduate_id,
  graduate_name: graduateName(c.graduate_id),
  course_label: c.course_label,
  state: c.state,
  received_on: c.received_on,
  version: c.version,
  created_at: c.created_at,
  updated_at: c.updated_at,
})

const toItem = (c: CaseRecord): ApplicationItem => ({ ...caseSummary(c), is_assigned_to_me: isAssigned(c, signedInUser.memberId) })

function toDetail(c: CaseRecord, decisionsEnabled: boolean): ApplicationDetail {
  const me = signedInUser.memberId
  const mine = c.assignments.find((a) => a.reviewer_id === me && a.state === 'ASSIGNED')
  const context = beneficiaryAuthContext(c.graduate_id)
  const hasReviewed = rules.reviewedThisCase(c, me)
  const readsAll = !isReviewerOnly() && signedInUser.role !== 'Records steward' && (hasReviewed || !mine)
  const current = new Set(rules.supporting(c).filter((r) => !isRecused(c, r.reviewer_id)).map((r) => r.id))
  const cycle = cycleOf(c.cycle_id)
  return {
    ...caseSummary(c),
    min_required_reviews: cycle.min_required_reviews,
    enrollment_id: null,
    enrollment_label: '',
    source: c.source,
    current_revision: c.current_revision,
    current_material_revision: c.current_material_revision,
    predecessor_application_id: null,
    withdrawal_reason: c.withdrawal_reason,
    decisions_enabled: decisionsEnabled,
    open_question: 'none',
    checklist: c.checklist,
    revisions: c.revisions.filter((r) => !isReviewerOnly() || r.kind !== 'RECONSIDERATION').toReversed(),
    assignments: isReviewerOnly() ? c.assignments.filter((a) => a.reviewer_id === me) : c.assignments,
    reviews: c.reviews
      .filter((r) => readsAll || r.reviewer_id === me)
      .map((r) => ({ ...r, is_current: current.has(r.id), may_follow_a_score: false }))
      .toReversed(),
    award: c.award && !isReviewerOnly() ? { id: c.award.id, state: c.award.state, version: c.award.version } : null,
    viewer: {
      can_manage: can(signedInUser, 'scholarship.manage', context),
      can_recommend: Boolean(mine) && can(signedInUser, 'scholarship.recommend', context),
      can_decide: can(signedInUser, 'scholarship.decide', context),
      can_reconsider: can(signedInUser, 'scholarship.reconsider', context),
      can_view_decisions: !isReviewerOnly(),
      reviewed_this_case: hasReviewed,
      assignment_id: mine?.id ?? null,
      assignment_version: mine?.version ?? null,
    },
  }
}

const toReceipt = (c: CaseRecord): ApplicationReceipt => ({
  id: c.id,
  reference_code: c.id,
  state: c.state,
  current_revision: c.current_revision,
  current_material_revision: c.current_material_revision,
  version: c.version,
})

function toAssignmentReceipt(c: CaseRecord, reviewerId: string): AssignmentReceipt {
  const row = c.assignments.find((a) => a.reviewer_id === reviewerId)
  if (!row) throw new NotFoundError('Assignment not found.')
  return {
    application_id: c.id,
    application_state: c.state,
    application_version: c.version,
    assignment_id: row.id,
    assignment_state: row.state,
    assignment_version: row.version,
    reviewer_id: reviewerId,
    version: c.version,
  }
}

const toAwardItem = (c: CaseRecord, award: DemoAward): AwardItem => ({
  id: award.id,
  application_id: c.id,
  reference_code: c.id,
  graduate_id: c.graduate_id,
  graduate_name: graduateName(c.graduate_id),
  course_label: c.course_label,
  state: award.state,
  hold_kind: award.hold_kind,
  activated_at: award.activated_at,
  starts_on: award.starts_on,
  ends_on: award.ends_on,
  amount_minor: award.amount_minor,
  currency: award.currency ?? '',
  version: award.version,
  created_at: award.created_at,
})

const awardReceipt = (c: CaseRecord): AwardReceipt => {
  if (!c.award) throw new NotFoundError('Award not found.')
  return { id: c.award.id, application_id: c.id, state: c.award.state, version: c.award.version }
}

const cycleReceipt = ({ id, state, version }: CycleRecord): CycleReceipt => ({ id, state, version })

function pageOf<T>(rows: readonly T[], cursor: string | null, size = PAGE_SIZE): CursorPage<T> {
  const start = Math.max(0, Number(cursor ?? 0) || 0)
  const end = start + size
  return { items: rows.slice(start, end), next_cursor: end < rows.length ? String(end) : null }
}

const eligibleReviewers = (c: CaseRecord) =>
  currentMembers()
    .filter((m) => m.id !== signedInUser.memberId && !isAssigned(c, m.id) && !isRecused(c, m.id))
    .map((m) => ({ user_id: m.id, name: m.name }))

const termsProblem = (terms: Partial<AwardTerms>) =>
  awardFormProblem({
    startsOn: terms.starts_on ?? '',
    endsOn: terms.ends_on ?? '',
    currency: terms.currency ?? 'KES',
    amount: terms.amount_minor == null ? '' : (terms.amount_minor / 100).toFixed(2),
    conditions: terms.conditions ?? '',
  })

const APPLICATION_ORDER = {
  '-created_at': (a: ApplicationItem, b: ApplicationItem) => b.created_at.localeCompare(a.created_at),
  created_at: (a: ApplicationItem, b: ApplicationItem) => a.created_at.localeCompare(b.created_at),
  reference_code: (a: ApplicationItem, b: ApplicationItem) => a.reference_code.localeCompare(b.reference_code),
  '-reference_code': (a: ApplicationItem, b: ApplicationItem) => b.reference_code.localeCompare(a.reference_code),
} as const

// --- Staff

export function createMockStaffApi({ decisionsEnabled }: { decisionsEnabled: boolean }): StaffApi {
  const changeCycle = (id: string, options: ChangeOptions, step: (cycle: CycleRecord) => Partial<CycleRecord>) =>
    once(options.key, async () => {
      assertAllowed(signedInUser, 'scholarship.manage', { requiredScope: { kind: 'ORGANIZATION' }, grantExpiresAt: signedInUser.grantExpiresAt })
      const cycle = cycleOf(id)
      if (cycle.version !== options.version) throw new ConflictError(null)
      return cycleReceipt(await cycles.updateAsync(id, cycle.version, { ...step(cycle), updated_at: new Date().toISOString() }))
    })

  const refuseTakenLabel = (label: string, id = '') => {
    const wanted = label.trim().toLowerCase()
    if (cycles.list().some((c) => c.id !== id && c.label.toLowerCase() === wanted)) rules.refuse('There is already a cycle with this name.', 'duplicate_cycle')
  }

  return {
    async getSummary() {
      await refresh()
      const visible = staffCases()
      const today = orgTodayIso()
      const active = isReviewerOnly() ? [] : visible.flatMap((c) => (c.award?.state === 'ACTIVE' ? [c.award] : []))
      const open = cycles.list().find((cycle) => rules.cycleTakesApplications(cycle, today))
      const workload = new Map<string, { reviewer_id: string; reviewer_name: string; open_assignments: number }>()
      for (const c of visible) {
        if (!rules.isUndecided(c.state)) continue
        for (const a of c.assignments) {
          if (a.state !== 'ASSIGNED' || isRecused(c, a.reviewer_id)) continue
          if (isReviewerOnly() && a.reviewer_id !== signedInUser.memberId) continue
          const row = workload.get(a.reviewer_id) ?? { reviewer_id: a.reviewer_id, reviewer_name: a.reviewer_name, open_assignments: 0 }
          workload.set(a.reviewer_id, { ...row, open_assignments: row.open_assignments + 1 })
        }
      }
      return {
        decisions_enabled: decisionsEnabled,
        as_of: today,
        open_cycle: open ? openCycle(open) : null,
        in_review: visible.filter((c) => c.state === 'SUBMITTED' || c.state === 'UNDER_REVIEW').length,
        decision_ready: visible.filter((c) => c.state === 'DECISION_READY').length,
        active_holders: active.filter((a) => a.starts_on && a.ends_on && a.starts_on <= today && today <= a.ends_on).length,
        active_incomplete_dates: active.filter((a) => !a.starts_on || !a.ends_on).length,
        workload: [...workload.values()].sort((a, b) => b.open_assignments - a.open_assignments),
      }
    },
    async listCycles(cursor) {
      if (!readsScholarships()) return { items: [], next_cursor: null }
      return pageOf(cycles.list().map(toCycle).sort((a, b) => b.created_at.localeCompare(a.created_at)), cursor)
    },
    async getCycle(id) {
      if (!readsScholarships()) throw new NotFoundError('Scholarship cycle not found.')
      return toCycle(cycleOf(id))
    },
    createCycle: (input, { key }) =>
      once(key, async () => {
        assertAllowed(signedInUser, 'scholarship.manage', { requiredScope: { kind: 'ORGANIZATION' }, grantExpiresAt: signedInUser.grantExpiresAt })
        check(cycleProblem(input))
        refuseTakenLabel(input.label)
        const at = new Date().toISOString()
        return cycleReceipt(await cycles.createAsync({ ...input, label: input.label.trim(), state: 'DRAFT', created_at: at, updated_at: at }))
      }),
    updateCycle: (id, changes, options) =>
      changeCycle(id, options, (cycle) => {
        const { min_required_reviews: reviews, required_checklist_keys: keys, score_visibility_policy: visibility } = changes
        if (cycle.state !== 'DRAFT' && [reviews, keys, visibility].some((change) => change !== undefined)) {
          rules.refuse('The number of reviews, the checklist and who sees scores can change only before a cycle opens.')
        }
        check(cycleProblem({ ...toCycle(cycle), ...changes }))
        if (changes.label !== undefined) refuseTakenLabel(changes.label, id)
        return changes
      }),
    moveCycle: (id, action, options) =>
      changeCycle(id, options, (cycle) => {
        requireStepUp()
        const isLegal = action === 'OPEN' ? cycle.state !== 'OPEN' : cycle.state === 'OPEN'
        if (!isLegal) rules.refuse(`A cycle that is ${cycle.state.toLowerCase()} cannot ${action.toLowerCase()}.`)
        return { state: action === 'OPEN' ? 'OPEN' : 'CLOSED' }
      }),

    async listApplications(query, cursor) {
      await refresh()
      const term = query.search.trim().toLowerCase()
      const rows = staffCases()
        .filter((c) => (!query.cycleId || c.cycle_id === query.cycleId) && (!query.state || c.state === query.state))
        .map(toItem)
        .filter((row) => !term || [row.graduate_name, row.reference_code, row.graduate_id].some((text) => text.toLowerCase().includes(term)))
      return pageOf(rows.sort((a, b) => APPLICATION_ORDER[query.sort](a, b) || a.id.localeCompare(b.id)), cursor)
    },
    async getApplication(id) {
      await refresh()
      return toDetail(staffCase(id), decisionsEnabled)
    },
    createApplication: (input, options) =>
      once(options.key, async () => {
        assertAllowed(signedInUser, 'scholarship.manage', beneficiaryAuthContext(input.graduate_id))
        await refresh()
        if (isLinked(signedInUser.memberId, input.graduate_id)) throw new UserFacingError('You are linked to this graduate, so someone else must record this.')
        return toReceipt(await startCase(input.graduate_id, input.cycle_id, input.course_label, 'STAFF_ENTRY'))
      }),
    reviseApplication: async (id, change, options) =>
      toReceipt(
        await changeCase(
          () => cases.get(id),
          'scholarship.manage',
          options,
          (c, needed, by) => {
            check(
              reasonProblem(change.summary),
              change.course_label === undefined ? null : courseProblem(change.course_label),
              ...(change.checklist ?? []).map((item) => evidenceProblem(item.evidence_ref ?? '')),
            )
            return rules.revise(
              c,
              {
                course: change.course_label?.trim(),
                checklist: change.checklist,
                summary: change.summary.trim(),
                declaredMaterial: change.is_material ?? false,
                byGraduate: false,
              },
              needed,
              by,
            )
          },
        ),
      ),
    moveApplication: async (id, step, options) =>
      toReceipt(
        await changeCase(
          () => cases.get(id),
          'scholarship.manage',
          options,
          (c, needed, by) => {
            if (step.action === 'SUBMIT') return rules.submit(c, cycleOf(c.cycle_id))
            const reason = step.reason?.trim() ?? ''
            check(reasonProblem(reason))
            if (step.action === 'WITHDRAW') return rules.withdraw(c, reason, by)
            return step.action === 'REQUEST_INFORMATION'
              ? rules.requestInformation(c, reason, by)
              : rules.recordInformation(c, reason, step.is_material ?? true, needed, by)
          },
        ),
      ),
    reconsider: async (id, input, options) =>
      toReceipt(
        await changeCase(
          () => cases.get(id),
          'scholarship.reconsider',
          options,
          (c, needed, by) => {
            check(reasonProblem(input.reason))
            return rules.reconsider(c, input.reason.trim(), input.award_action, needed, by)
          },
          { stepUp: true },
        ),
      ),

    async listAssignments(id) {
      await refresh()
      const c = staffCase(id)
      return {
        items: isReviewerOnly() ? c.assignments.filter((a) => a.reviewer_id === signedInUser.memberId) : c.assignments,
        eligible_reviewers: can(signedInUser, 'scholarship.manage', beneficiaryAuthContext(c.graduate_id)) ? eligibleReviewers(c) : [],
      }
    },
    changeAssignment: async (id, change, options) => {
      const saved = await changeCase(
        () => cases.get(id),
        'scholarship.manage',
        options,
        (c, needed, by) => {
          if (change.action === 'REMOVE') {
            check(reasonProblem(change.reason))
            return rules.removeReviewer(c, change.reviewer_id, change.reason.trim(), needed, by)
          }
          const reviewer = eligibleReviewers(c).find((person) => person.user_id === change.reviewer_id)
          if (!reviewer) return rules.refuse('Choose someone with review authority and no conflict of interest.', 'validation_failed')
          return rules.assign(c, { id: reviewer.user_id, name: reviewer.name }, needed, by)
        },
      )
      return toAssignmentReceipt(saved, change.reviewer_id)
    },
    declareConflict: async (id, assignmentId, input, options) => {
      const row = cases.get(id)?.assignments.find((a) => a.id === assignmentId)
      const reviewerId = row?.reviewer_id ?? ''
      const saved = await changeCase(
        () => cases.get(id),
        reviewerId === signedInUser.memberId ? 'scholarship.recommend' : 'scholarship.manage',
        options,
        (c, needed, by) => {
          if (!row) throw new NotFoundError('Assignment not found.')
          if (row.version !== options.version) throw new ConflictError(null)
          check(reasonProblem(input.reason))
          return rules.recuse(c, reviewerId, input.reason.trim(), needed, by)
        },
        { version: input.expected_application_version },
      )
      return toAssignmentReceipt(saved, reviewerId)
    },
    stepAway: (id, reason, options) =>
      once(options.key, async () => {
        await refresh()
        const c = staffCase(id)
        if (c.version !== options.version) throw new ConflictError(null)
        check(reasonProblem(reason))
        const by = act()
        const saved = await save(c, rules.recuse(c, by.id, reason.trim(), cycleOf(c.cycle_id).min_required_reviews, by))
        return { id: `${id}-${by.id}`, application_id: id, user_id: by.id, version: saved.version }
      }),
    submitReview: async (assignmentId, input, options) => {
      const saved = await changeCase(
        () => caseOfAssignment(assignmentId),
        'scholarship.recommend',
        options,
        (c, needed, by) => {
          const row = c.assignments.find((a) => a.id === assignmentId && a.reviewer_id === by.id)
          if (!row) throw new NotFoundError('Assignment not found.')
          if (row.version !== options.version) throw new ConflictError(null)
          check(longTextProblem(input.rationale, 'the rationale'))
          return rules.review(c, { ...input, rationale: input.rationale.trim() }, needed, by)
        },
        { version: input.expected_application_version },
      )
      const latest = saved.reviews.at(-1)
      const row = saved.assignments.find((a) => a.id === assignmentId)
      return {
        id: latest?.id ?? '',
        application_id: saved.id,
        application_state: saved.state,
        application_version: saved.version,
        assignment_id: assignmentId,
        revision_number: latest?.revision_number ?? saved.current_revision,
        version: row?.version ?? 1,
      }
    },
    async listDecisions(id) {
      if (isReviewerOnly()) throw new UserFacingError('Only scholarship staff can view decisions.')
      return staffCase(id).decisions.toReversed()
    },
    recordDecision: async (id, input, options) => {
      const saved = await changeCase(
        () => cases.get(id),
        'scholarship.decide',
        options,
        (c, needed, by) => {
          if (!decisionsEnabled) rules.refuse('Final decisions are on hold until the board ratifies the scholarship policy.', 'policy_ratification_required')
          check(longTextProblem(input.reason, 'the reason'))
          return rules.decide(c, { ...input, reason: input.reason.trim() }, needed, by)
        },
        { stepUp: true },
      )
      return {
        id: saved.decisions.at(-1)?.id ?? '',
        application_id: id,
        application_state: saved.state,
        outcome: input.outcome,
        revision_number: saved.current_revision,
        award_state: saved.award?.state ?? null,
        version: saved.version,
      }
    },

    async listAwards(filter, cursor) {
      if (isReviewerOnly()) throw new UserFacingError('Only scholarship staff can view awards.')
      await refresh()
      const rows = staffCases().flatMap((c) => (c.award ? [toAwardItem(c, c.award)] : []))
      return pageOf(
        rows.filter((a) => (!filter.state || a.state === filter.state) && (!filter.applicationId || a.application_id === filter.applicationId)),
        cursor,
      )
    },
    async getAward(id): Promise<AwardDetail> {
      const found = caseOfAward(id)
      if (isReviewerOnly() || !found?.award) throw new NotFoundError('Award not found.')
      const c = staffCase(found.id)
      return { ...toAwardItem(c, found.award), conditions: found.award.conditions, history: found.award.history.toReversed() }
    },
    createAward: async (applicationId, terms, reason, options) =>
      awardReceipt(
        await changeCase(
          () => cases.get(applicationId),
          'scholarship.manage',
          options,
          (c, _needed, by) => {
            check(termsProblem(terms), reasonProblem(reason))
            return rules.createAward(c, terms, reason.trim(), by)
          },
          { stepUp: true },
        ),
      ),
    updateAward: async (id, changes, options) => {
      const saved = await changeCase(
        () => caseOfAward(id),
        'scholarship.manage',
        options,
        (c) => {
          const award = awardAt(c, options.version)
          check(termsProblem({ ...award, ...changes }))
          return { ...c, award: rules.changeAwardTerms(award, changes) }
        },
        { version: null },
      )
      return awardReceipt(saved)
    },
    moveAward: async (id, action, reason, options) => {
      const saved = await changeCase(
        () => caseOfAward(id),
        'scholarship.manage',
        options,
        (c, _needed, by) => {
          check(reasonProblem(reason))
          return { ...c, award: rules.moveAward(awardAt(c, options.version), action, c.state, reason.trim(), by) }
        },
        { version: null, stepUp: true },
      )
      return awardReceipt(saved)
    },
  }
}

function awardAt(c: CaseRecord, version: number): DemoAward {
  if (!c.award) throw new NotFoundError('Award not found.')
  if (c.award.version !== version) throw new ConflictError(null)
  return c.award
}

async function startCase(graduateId: string, cycleId: string, course: string, source: CaseFields['source']): Promise<CaseRecord> {
  check(courseProblem(course))
  const cycle = cycleOf(cycleId)
  if (!rules.cycleTakesApplications(cycle)) rules.refuse(`${cycle.label} is closed to new applications.`, 'cycle_closed')
  if (!isPortalGraduate(graduateId)) throw new UserFacingError('Only active graduates can apply for a scholarship.')
  if (cases.list().some((c) => !c.archivedAt && c.graduate_id === graduateId && c.cycle_id === cycleId)) {
    rules.refuse(`There is already a ${cycle.label} application for this graduate.`, 'duplicate_application')
  }
  return cases.createAsync(rules.newCase({ cycle, graduateId, course: course.trim(), source }, act()))
}

// --- The graduate's own pages

const toPortal = (c: CaseRecord): PortalApplication => ({
  id: c.id,
  reference_code: c.id,
  graduate_id: c.graduate_id,
  cycle_id: c.cycle_id,
  cycle_label: cycleOf(c.cycle_id).label,
  course_label: c.course_label,
  enrollment_id: null,
  predecessor_application_id: null,
  state: shownToGraduate(c.state),
  current_revision: c.current_revision,
  received_on: c.received_on,
  withdrawal_reason: c.withdrawal_reason,
  information_request: c.state === 'NEEDS_INFORMATION' ? (c.revisions.findLast((r) => r.kind === 'INFORMATION_REQUESTED')?.summary ?? '') : '',
  checklist: c.checklist.map(({ item_key, is_required, status }) => ({ item_key, is_required, status })),
  award: c.award && {
    state: c.award.state,
    starts_on: c.award.starts_on,
    ends_on: c.award.ends_on,
    amount_minor: c.award.amount_minor,
    currency: c.award.currency ?? '',
    conditions: c.award.conditions,
  },
  version: c.portal_version,
  created_at: c.created_at,
})

const portalReceipt = (c: CaseRecord): PortalReceipt => ({
  id: c.id,
  reference_code: c.id,
  state: shownToGraduate(c.state),
  current_revision: c.current_revision,
  version: c.portal_version,
})

const ownGraduateId = () => teamMemberStore.get(signedInUser.memberId)?.graduateId?.trim() ?? ''

function portalCase(id: string): CaseRecord {
  const found = cases.get(id)
  if (!found || found.archivedAt) throw new NotFoundError('Application not found.')
  assertPortalGraduateAccess(found.graduate_id)
  return found
}

function assertPortalWrite(graduateId: string) {
  assertPortalGraduateWrite(graduateId, 'portal.application.manage')
}

const changeOwn = (graduateId: string, id: string, options: ChangeOptions, step: (c: CaseRecord, needed: number, by: Act) => CaseFields) =>
  once(options.key, async () => {
    assertPortalWrite(graduateId)
    await refresh()
    const c = portalCase(id)
    assertPortalWrite(c.graduate_id)
    if (c.portal_version !== options.version) throw new ConflictError(null)
    return portalReceipt(await save(c, step(c, cycleOf(c.cycle_id).min_required_reviews, act())))
  })

export const mockPortalApi: PortalApi = {
  async listMine(graduateId, cursor) {
    await refresh()
    if (!graduateId && !isPortalGraduate(ownGraduateId())) {
      assertGrantLive(signedInUser)
      return { items: [], next_cursor: null, graduates: [], open_cycles: [], is_preview: true }
    }
    const id = graduateId || ownGraduateId()
    assertPortalGraduateAccess(id)
    const mine = cases.list().filter((c) => !c.archivedAt && c.graduate_id === id)
    const page = pageOf(mine.map(toPortal).sort((a, b) => b.created_at.localeCompare(a.created_at)), cursor)
    return {
      ...page,
      graduates: portalGraduates().filter((g) => g.id === id),
      open_cycles: cycles.list().filter((cycle) => rules.cycleTakesApplications(cycle)).map(openCycle),
      is_preview: ownGraduateId() !== id,
    }
  },
  getMine: async (id) => toPortal(portalCase(id)),
  start: (access, input, { key }: WriteOptions) =>
    once(key, async () => {
      assertPortalWrite(access.graduateId)
      await refresh()
      return portalReceipt(await startCase(access.graduateId, input.cycle_id, input.course_label, 'PORTAL'))
    }),
  revise: (access, id, change, options) =>
    changeOwn(access.graduateId, id, options, (c, needed, by) => {
      check(reasonProblem(change.summary, 'the note'), change.course_label === undefined ? null : courseProblem(change.course_label))
      return rules.revise(
        c,
        { course: change.course_label?.trim(), summary: change.summary.trim(), declaredMaterial: change.is_material ?? false, byGraduate: true },
        needed,
        by,
      )
    }),
  move: (access, id, step, options) =>
    changeOwn(access.graduateId, id, options, (c, _needed, by) => {
      if (step.action === 'SUBMIT') return rules.submit(c, cycleOf(c.cycle_id))
      check(reasonProblem(step.reason))
      return rules.withdraw(c, step.reason.trim(), by)
    }),
  async awardHistory(id, cursor) {
    const steps = portalCase(id).award?.history ?? []
    return pageOf(
      steps.map((step) => ({
        sequence: step.sequence,
        action: step.action === 'RECONSIDERATION_HOLD' ? 'HOLD' : step.action,
        state: step.to_state,
        at: step.created_at,
      })),
      cursor,
    )
  },
  /** The demo has no rules to judge anyone by. */
  async getEligibility(id) {
    portalCase(id)
    return { evaluation_id: null, outcome: null, details_removed: false, reasons: [], criteria: [], evaluated_at: null, can_contest: false, contest: null }
  },
  contest: async () => rules.refuse('There is no result to look at again.', 'invalid_state_transition'),
}

/** Decisions wait for the board in the demo too, as they do on a server nobody has switched them on for. */
export const mockStaffApi = createMockStaffApi({ decisionsEnabled: false })
