import { canReadBeneficiaryVia } from './authContext'
import { beneficiaryAuthContext, beneficiaryStore, type Page } from './beneficiaryList'
import type { CountItem } from './dashboard'
import { localTodayIso } from './dates'
import { asOfDate } from './engagement'
import { graduateById } from './graduates'
import { queueMessage, type MessageTemplate } from './messages'
import { UserFacingError } from './errors'
import { ConflictError, createMockStore, type StoredRecord } from './mockStore'
import { assertAllowed, assertGrantLive, canAccessSection, type AuthorizationContext } from './permissions'
import { useCallback, useSyncExternalStore } from 'react'
import { signedInUser, useSignedInUser } from './session'
import { applySort, type SortState, type SortValue } from './sort'
import { currentMembers, teamMemberStore } from './teamMembers'
import {
  assignReviewer,
  awardState,
  changeAward,
  currentRecommendations,
  decide,
  newCase,
  reconsider,
  recommend,
  revise,
  ScholarshipRuleError,
  submit,
  type AwardEvent,
  type Outcome,
  type ScholarshipCase,
  type Verdict,
} from './scholarshipCase'

export const scholarshipCycles = ['PSS 2025', 'PSS 2024'] as const
export type ScholarshipCycle = (typeof scholarshipCycles)[number]

export const cycleDetails: Record<ScholarshipCycle, { state: 'Open' | 'Closed'; opens: string; closes: string }> = {
  'PSS 2025': { state: 'Open', opens: '2025-02-01', closes: '2025-05-30' },
  'PSS 2024': { state: 'Closed', opens: '2024-02-01', closes: '2024-05-31' },
}

export const applicationStates = [
  'Draft',
  'Submitted',
  'Under Review',
  'Needs Information',
  'Decision Ready',
  'Approved',
  'Declined',
  'Withdrawn',
] as const
export type ApplicationState = (typeof applicationStates)[number]

export const applicationStateStyles: Record<ApplicationState, string> = {
  Draft: 'bg-surface-muted text-ink-soft',
  Submitted: 'bg-action/10 text-action',
  'Under Review': 'bg-action/10 text-action',
  'Needs Information': 'bg-warning/10 text-warning',
  'Decision Ready': 'bg-warning/10 text-warning',
  Approved: 'bg-success/10 text-success',
  Declined: 'bg-danger/10 text-danger',
  Withdrawn: 'bg-surface-muted text-ink-soft',
}

const inReviewStates: readonly ApplicationState[] = ['Submitted', 'Under Review', 'Needs Information']

export type AwardState = 'Pending Activation' | 'Active' | 'On Hold' | 'Completed' | 'Cancelled'

export const awardStateStyles: Record<AwardState, string> = {
  'Pending Activation': 'bg-warning/10 text-warning',
  Active: 'bg-success/10 text-success',
  'On Hold': 'bg-warning/10 text-warning',
  Completed: 'bg-surface-muted text-ink-soft',
  Cancelled: 'bg-danger/10 text-danger',
}

export interface ScholarshipAward {
  state: AwardState
  start: string | null
  end: string | null
}

export interface ScholarshipApplicationRow {
  id: string
  version: number
  graduateId: string
  graduate: string
  initials: string
  cycle: ScholarshipCycle
  course: string
  received: string | null
  state: ApplicationState
  itemsReceived: number
  itemsRequired: number
  recommendations: number
  reviewers: number
  award: ScholarshipAward | null
}

export interface ScholarshipQuery {
  search: string
  cycle: ScholarshipCycle | 'all'
  state: ApplicationState | 'all'
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface ScholarshipSummary {
  openCycle: ScholarshipCycle | null
  inReview: number
  decisionReady: number
  activeHolders: number
  activeIncompleteDates: number
  workload: { cycle: ScholarshipCycle; total: number; byState: CountItem[] }[]
}

const items = 5

const seeds: readonly Omit<ScholarshipApplicationRow, 'graduate' | 'initials' | 'version'>[] = [
  { id: 'APP-25-001', graduateId: 'KH-0412', cycle: 'PSS 2025', course: 'BSc Nursing, Moi University', received: '2025-02-10', state: 'Under Review', itemsReceived: 5, itemsRequired: items, recommendations: 1, reviewers: 2, award: null },
  { id: 'APP-25-002', graduateId: 'KH-0388', cycle: 'PSS 2025', course: 'BCom, University of Nairobi', received: '2025-02-14', state: 'Decision Ready', itemsReceived: 5, itemsRequired: items, recommendations: 2, reviewers: 2, award: null },
  { id: 'APP-25-003', graduateId: 'KH-0421', cycle: 'PSS 2025', course: 'Diploma in Clinical Medicine, KMTC Kisumu', received: '2025-02-20', state: 'Needs Information', itemsReceived: 3, itemsRequired: items, recommendations: 0, reviewers: 1, award: null },
  { id: 'APP-25-004', graduateId: 'KH-0397', cycle: 'PSS 2025', course: 'BEd Arts, Kenyatta University', received: '2025-03-02', state: 'Submitted', itemsReceived: 5, itemsRequired: items, recommendations: 0, reviewers: 0, award: null },
  { id: 'APP-25-005', graduateId: 'KH-0405', cycle: 'PSS 2025', course: 'BSc Computer Science, JKUAT', received: '2025-03-05', state: 'Under Review', itemsReceived: 5, itemsRequired: items, recommendations: 0, reviewers: 2, award: null },
  { id: 'APP-25-006', graduateId: 'KH-0379', cycle: 'PSS 2025', course: 'Diploma in Electrical Engineering, Kisumu National Polytechnic', received: '2025-03-11', state: 'Withdrawn', itemsReceived: 2, itemsRequired: items, recommendations: 0, reviewers: 0, award: null },
  { id: 'APP-25-007', graduateId: 'KH-0430', cycle: 'PSS 2025', course: 'BSc Agriculture, Egerton University', received: null, state: 'Draft', itemsReceived: 1, itemsRequired: items, recommendations: 0, reviewers: 0, award: null },
  { id: 'APP-25-008', graduateId: 'KH-0391', cycle: 'PSS 2025', course: 'LLB, Moi University', received: '2025-04-02', state: 'Submitted', itemsReceived: 5, itemsRequired: items, recommendations: 0, reviewers: 0, award: null },
  { id: 'APP-24-011', graduateId: 'KH-0412', cycle: 'PSS 2024', course: 'BSc Nursing, Moi University', received: '2024-03-04', state: 'Approved', itemsReceived: 5, itemsRequired: items, recommendations: 2, reviewers: 2, award: { state: 'Active', start: '2024-09-02', end: '2025-08-29' } },
  { id: 'APP-24-012', graduateId: 'KH-0388', cycle: 'PSS 2024', course: 'BCom, University of Nairobi', received: '2024-03-06', state: 'Approved', itemsReceived: 5, itemsRequired: items, recommendations: 1, reviewers: 1, award: { state: 'Active', start: '2024-09-02', end: null } },
  { id: 'APP-24-013', graduateId: 'KH-0350', cycle: 'PSS 2024', course: 'BSc Nursing, Kenyatta University', received: '2024-03-12', state: 'Approved', itemsReceived: 5, itemsRequired: items, recommendations: 2, reviewers: 2, award: { state: 'On Hold', start: '2024-09-02', end: '2025-08-29' } },
  { id: 'APP-24-014', graduateId: 'KH-0362', cycle: 'PSS 2024', course: 'BEd Science, Maseno University', received: '2024-03-15', state: 'Declined', itemsReceived: 5, itemsRequired: items, recommendations: 2, reviewers: 2, award: null },
  { id: 'APP-24-015', graduateId: 'KH-0344', cycle: 'PSS 2024', course: 'Diploma in Nursing, KMTC Nairobi', received: '2024-03-20', state: 'Approved', itemsReceived: 5, itemsRequired: items, recommendations: 1, reviewers: 1, award: { state: 'Completed', start: '2024-01-08', end: '2024-12-13' } },
  { id: 'APP-24-016', graduateId: 'KH-0371', cycle: 'PSS 2024', course: 'BSc Actuarial Science, Strathmore University', received: '2024-04-01', state: 'Approved', itemsReceived: 5, itemsRequired: items, recommendations: 2, reviewers: 2, award: { state: 'Pending Activation', start: null, end: null } },
]

type SeedRow = (typeof seeds)[number]

export interface ScholarshipRecord extends StoredRecord {
  application: ScholarshipCase
  received: string | null
  itemsReceived: number
  itemsRequired: number
  awardStart: string | null
  awardEnd: string | null
}

type Step = (application: ScholarshipCase, by: string, at: string) => ScholarshipCase

const seededBy = 'Programme Lead'

function seedCase(row: SeedRow): ScholarshipCase {
  const at = row.received ?? `${row.cycle.slice(-4)}-01-01`
  const reviewers = Array.from({ length: row.reviewers }, (_, i) => `Reviewer ${i + 1}`)
  const verdict = row.state === 'Declined' ? ('Decline' as const) : ('Award' as const)
  const award = (state: AwardState): AwardEvent => ({ state, by: seededBy, reason: 'Recorded before BeneMS', at })
  return {
    graduateId: row.graduateId,
    cycle: row.cycle,
    course: row.course,
    state: row.state,
    revisions: [{ number: 1, at, by: row.graduateId, summary: 'Application started', material: true }],
    reviewers,
    recommendations: reviewers.slice(0, row.recommendations).map((reviewer) => ({ reviewer, revision: 1, verdict, note: '', at })),
    decisions:
      row.state === 'Approved' || row.state === 'Declined'
        ? [{ by: seededBy, revision: 1, outcome: row.state, reason: 'Recorded before BeneMS', at }]
        : [],
    awardHistory: !row.award ? [] : row.award.state === 'On Hold' ? [award('Active'), award('On Hold')] : [award(row.award.state)],
  }
}

const store = createMockStore<ScholarshipRecord>({
  key: 'scholarships',
  revision: 1,
  seed: seeds.map((row) => ({
    id: row.id,
    version: 1,
    archivedAt: null,
    application: seedCase(row),
    received: row.received,
    itemsReceived: row.itemsReceived,
    itemsRequired: row.itemsRequired,
    awardStart: row.award?.start ?? null,
    awardEnd: row.award?.end ?? null,
  })),
  nextId: (taken) => {
    const prefix = `APP-${scholarshipCycles[0].slice(-2)}-`
    let n = 1
    while (taken.has(prefix + String(n).padStart(3, '0'))) n++
    return prefix + String(n).padStart(3, '0')
  },
})

function toRow(record: ScholarshipRecord): ScholarshipApplicationRow {
  const c = record.application
  const { name, initials } = graduateById(c.graduateId)
  const award = awardState(c)
  return {
    id: record.id,
    version: record.version,
    graduateId: c.graduateId,
    graduate: name,
    initials,
    cycle: c.cycle,
    course: c.course,
    received: record.received,
    state: c.state,
    itemsReceived: record.itemsReceived,
    itemsRequired: record.itemsRequired,
    recommendations: currentRecommendations(c).length,
    reviewers: c.reviewers.length,
    award: award ? { state: award, start: record.awardStart, end: record.awardEnd } : null,
  }
}

export const hydrateScholarships = () => store.hydrate()
export const refreshScholarships = () => store.refresh()

function ownActiveGraduateId(): string {
  const member = teamMemberStore.get(signedInUser.memberId)
  if (!member || member.archivedAt || !member.graduateId) return ''
  const ben = beneficiaryStore.get(member.graduateId)
  if (ben?.archivedAt) return ''
  return member.graduateId
}

function canReadAllScholarships(): boolean {
  return canAccessSection(signedInUser, 'Education') || canAccessSection(signedInUser, 'Beneficiaries')
}

/** Staff see only applicants whose records they may read; an applicant always sees their own. */
function canSeeApplicant(graduateId: string): boolean {
  const own = ownActiveGraduateId()
  if (own && own === graduateId.trim()) return true
  return canReadBeneficiaryVia(['Education', 'Beneficiaries'], graduateId)
}

const applicationRows = (): ScholarshipApplicationRow[] =>
  store
    .list()
    .filter((r) => !r.archivedAt && canSeeApplicant(r.application.graduateId))
    .map(toRow)

export const applicationsFor = (graduateId: string) => {
  if (!canSeeApplicant(graduateId)) return []
  return applicationRows().filter((r) => r.graduateId === graduateId)
}

/** Zero unless staff can read this graduate's records, so delete-impact lists never leak a count. */
export const applicationCount = (graduateId: string) =>
  canReadBeneficiaryVia(['Education', 'Beneficiaries'], graduateId)
    ? applicationRows().filter((r) => r.graduateId === graduateId).length
    : 0

export const applicationCase = (id: string): ScholarshipCase | null => {
  const rec = store.get(id)
  if (!rec || !canSeeApplicant(rec.application.graduateId)) return null
  return rec.application
}

export const useApplicationCase = (id: string): ScholarshipCase | null => {
  const user = useSignedInUser()
  const getRecord = useCallback(() => store.get(id) ?? null, [id])
  const rec = useSyncExternalStore(store.subscribe, getRecord, getRecord)
  const getMember = useCallback(() => teamMemberStore.get(user.memberId), [user.memberId])
  const member = useSyncExternalStore(teamMemberStore.subscribe, getMember, getMember)
  const gradId = member && !member.archivedAt ? (member.graduateId ?? '') : ''
  const getGraduate = useCallback(() => (gradId ? beneficiaryStore.get(gradId) : null), [gradId])
  useSyncExternalStore(beneficiaryStore.subscribe, getGraduate, getGraduate)
  if (!rec || !canSeeApplicant(rec.application.graduateId)) return null
  return rec.application
}

export const awardHistory = (id: string): readonly AwardEvent[] => {
  const rec = store.get(id)
  if (!rec || !canSeeApplicant(rec.application.graduateId)) return []
  return rec.application.awardHistory
}

const now = () => new Date().toISOString()

export const scholarshipDeskId = 'VOL-001'

const memberIdFor = (name: string) => currentMembers().find((m) => m.name === name)?.id

const reopened = (before: ScholarshipCase, after: ScholarshipCase) =>
  (before.state === 'Approved' || before.state === 'Declined') && (after.state === 'Under Review' || after.state === 'Submitted')

function noticesFor(before: ScholarshipCase, after: ScholarshipCase): [string, MessageTemplate][] {
  const notices: [string, MessageTemplate][] = []
  const waiting = (c: ScholarshipCase) => c.state === 'Draft' || c.state === 'Needs Information'
  if (waiting(before) && !waiting(after)) notices.push([scholarshipDeskId, 'application_submitted'])
  for (const r of after.reviewers.filter((r) => !before.reviewers.includes(r))) {
    const id = memberIdFor(r)
    if (id) notices.push([id, 'review_assigned'])
  }
  if (after.state === 'Decision Ready' && before.state !== 'Decision Ready') notices.push([scholarshipDeskId, 'decision_ready'])
  if (after.decisions.length > before.decisions.length || reopened(before, after)) notices.push([after.graduateId, 'application_update'])
  else if (after.awardHistory.length > before.awardHistory.length) notices.push([after.graduateId, 'award_changed'])
  return notices
}

/**
 * Authorization runs against the fetched record before the version check, so a stale version can never
 * return an application the signed-in person may not see inside the conflict.
 */
async function applyToApplication(
  id: string,
  version: number,
  authorize: (application: ScholarshipCase) => void,
  step: Step,
): Promise<ScholarshipApplicationRow> {
  await Promise.all([store.refreshOne(id), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  const record = store.get(id)
  if (!record) throw new ConflictError(null)
  authorize(record.application)
  if (record.version !== version) throw new ConflictError(record)
  if (record.archivedAt) throw new UserFacingError('This application is archived and cannot be changed.')
  const application = step(record.application, signedInUser.name, now())
  const received = record.received ?? (application.state === 'Draft' ? null : localTodayIso())
  const row = toRow(await store.updateAsync(id, version, { application, received }))
  for (const [recipientId, template] of noticesFor(record.application, application)) {
    try {
      await queueMessage(recipientId, template, id)
    } catch {
      // Best-effort notification: the application update has already committed.
    }
  }
  return row
}

function assertApplicantOrManager(graduateId: string, editableState: boolean) {
  assertGrantLive(signedInUser)
  const targetId = graduateId.trim()
  const ownGraduateId = ownActiveGraduateId()
  if (editableState && ownGraduateId !== '' && ownGraduateId === targetId) return
  assertAllowed(signedInUser, 'scholarship.manage', beneficiaryAuthContext(targetId))
}

export async function createApplication(
  input: Pick<ScholarshipCase, 'graduateId' | 'cycle' | 'course'>,
): Promise<ScholarshipApplicationRow> {
  await Promise.all([store.refresh(), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  const graduateId = input.graduateId.trim()
  assertApplicantOrManager(graduateId, true)
  if (!Object.prototype.hasOwnProperty.call(cycleDetails, input.cycle) || cycleDetails[input.cycle].state !== 'Open') {
    throw new ScholarshipRuleError(`${input.cycle} is closed to new applications.`)
  }
  if (beneficiaryStore.get(graduateId)?.archivedAt) {
    throw new ScholarshipRuleError('Archived graduate records cannot start new applications.')
  }
  if (applicationRows().some((r) => r.graduateId === graduateId && r.cycle === input.cycle))
    throw new ScholarshipRuleError(`There is already a ${input.cycle} application for this graduate.`)
  const application = newCase({ ...input, graduateId }, signedInUser.name, now())
  return toRow(await store.createAsync({ application, received: null, itemsReceived: 0, itemsRequired: items, awardStart: null, awardEnd: null }))
}

const authorizeApplicantOrManager = (c: ScholarshipCase) =>
  assertApplicantOrManager(c.graduateId, c.state === 'Draft' || c.state === 'Needs Information')

export const submitApplication = (id: string, version: number) =>
  applyToApplication(id, version, authorizeApplicantOrManager, (c) => submit(c))

export const reviseApplication = (id: string, version: number, change: { summary: string; material: boolean; course?: string }) =>
  applyToApplication(id, version, authorizeApplicantOrManager, (c, by, at) =>
    revise({ ...c, course: change.course ?? c.course }, by, change.summary, change.material, at),
  )

const authorizeManager = (c: ScholarshipCase) =>
  assertAllowed(signedInUser, 'scholarship.manage', beneficiaryAuthContext(c.graduateId))

export const assignApplicationReviewer = (id: string, version: number, reviewer: string) => {
  assertAllowed(signedInUser, 'scholarship.manage', { grantExpiresAt: signedInUser.grantExpiresAt })
  return applyToApplication(id, version, authorizeManager, (c) => assignReviewer(c, reviewer))
}

const sameName = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase()

/** Team member ids for people recorded by name on a case (reviewers and recommendations store names). */
function memberIdsNamed(names: readonly string[]): string[] {
  return teamMemberStore
    .list()
    .filter((m) => names.some((n) => sameName(n, m.name)))
    .map((m) => m.id)
}

/**
 * Review context for one application: reviewers who already recommended on the current revision are
 * barred from acting on it again (separation of duties), and a team member linked to the applicant's
 * own graduate profile is recused (conflict of interest).
 */
export function scholarshipReviewContext(c: ScholarshipCase): AuthorizationContext {
  const applicantId = c.graduateId.trim()
  return {
    disallowActorIds: memberIdsNamed(currentRecommendations(c).map((r) => r.reviewer)),
    conflictedMemberIds: teamMemberStore
      .list()
      .filter((m) => !m.archivedAt && typeof m.graduateId === 'string' && m.graduateId.trim() === applicantId)
      .map((m) => m.id),
    ...beneficiaryAuthContext(applicantId),
  }
}

export const recommendOnApplication = (id: string, version: number, verdict: Verdict, note: string) => {
  assertAllowed(signedInUser, 'scholarship.recommend', { grantExpiresAt: signedInUser.grantExpiresAt })
  return applyToApplication(
    id,
    version,
    (c) => assertAllowed(signedInUser, 'scholarship.recommend', scholarshipReviewContext(c)),
    (c, by, at) => recommend(c, by, verdict, note, at),
  )
}

export const decideApplication = (id: string, version: number, outcome: Outcome, reason: string) => {
  assertAllowed(signedInUser, 'scholarship.decide', { grantExpiresAt: signedInUser.grantExpiresAt })
  return applyToApplication(
    id,
    version,
    (c) => assertAllowed(signedInUser, 'scholarship.decide', scholarshipReviewContext(c)),
    (c, by, at) => decide(c, by, outcome, reason, at),
  )
}

export const reconsiderApplication = (id: string, version: number, reason: string) => {
  assertAllowed(signedInUser, 'scholarship.reconsider', { grantExpiresAt: signedInUser.grantExpiresAt })
  return applyToApplication(
    id,
    version,
    (c) => assertAllowed(signedInUser, 'scholarship.reconsider', beneficiaryAuthContext(c.graduateId)),
    (c, by, at) => reconsider(c, by, reason, at),
  )
}

export const changeApplicationAward = (id: string, version: number, state: AwardState, reason: string) => {
  assertAllowed(signedInUser, 'scholarship.manage', { grantExpiresAt: signedInUser.grantExpiresAt })
  return applyToApplication(id, version, authorizeManager, (c, by, at) => changeAward(c, state, by, reason, at))
}

const activeAwardsOf = (rows: readonly ScholarshipApplicationRow[]) =>
  rows.flatMap((a) => (a.award?.state === 'Active' ? [{ graduateId: a.graduateId, award: a.award }] : []))

const hasKnownDates = (award: ScholarshipAward) => award.start !== null && award.end !== null

export async function fetchScholarshipSummary(): Promise<ScholarshipSummary> {
  if (!canReadAllScholarships()) {
    return { openCycle: null, inReview: 0, decisionReady: 0, activeHolders: 0, activeIncompleteDates: 0, workload: [] }
  }
  await Promise.all([store.refresh(), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  const applications = applicationRows()
  const activeAwards = activeAwardsOf(applications)
  const holders = new Set(
    activeAwards
      .filter(({ award: { start, end } }) => start !== null && end !== null && start <= asOfDate && asOfDate <= end)
      .map((a) => a.graduateId),
  )
  const incomplete = new Set(activeAwards.filter(({ award }) => !hasKnownDates(award)).map((a) => a.graduateId))
  return {
    openCycle: scholarshipCycles.find((c) => cycleDetails[c].state === 'Open') ?? null,
    inReview: applications.filter((a) => inReviewStates.includes(a.state)).length,
    decisionReady: applications.filter((a) => a.state === 'Decision Ready').length,
    activeHolders: holders.size,
    activeIncompleteDates: incomplete.size,
    workload: scholarshipCycles.map((cycle) => {
      const rows = applications.filter((a) => a.cycle === cycle)
      return {
        cycle,
        total: rows.length,
        byState: applicationStates
          .map((state) => ({ label: state, count: rows.filter((a) => a.state === state).length }))
          .filter((s) => s.count > 0),
      }
    }),
  }
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const applicationSortValues: Record<string, ((a: ScholarshipApplicationRow) => SortValue) | undefined> = {
  graduate: (a) => a.graduate,
  course: (a) => a.course,
  received: (a) => a.received,
  state: (a) => a.state,
}

export async function fetchScholarshipApplications(query: ScholarshipQuery): Promise<Page<ScholarshipApplicationRow>> {
  if (!canReadAllScholarships()) return { rows: [], total: 0 }
  await Promise.all([store.refresh(), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  const term = query.search.trim().toLowerCase()
  const matches = applicationRows().filter(
    (a) =>
      (query.cycle === 'all' || a.cycle === query.cycle) &&
      (query.state === 'all' || a.state === query.state) &&
      (!term || a.graduate.toLowerCase().includes(term) || a.graduateId.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, applicationSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}
