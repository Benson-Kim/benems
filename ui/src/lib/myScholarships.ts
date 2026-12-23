import { UserFacingError } from './errors'
import { ConflictError } from './mockStore'
import { beneficiaryStore } from './beneficiaryList'
import { assertPortalGraduateAccess, assertPortalGraduateWrite, isPortalGraduate } from './portal'
import { teamMemberStore } from './teamMembers'
import {
  applicationCase,
  applicationsFor,
  applicationStateStyles,
  awardHistory,
  awardStateStyles,
  createApplication,
  cycleDetails,
  refreshScholarships,
  reviseApplication,
  scholarshipCycles,
  submitApplication,
  type ApplicationState,
  type AwardState,
  type ScholarshipApplicationRow,
  type ScholarshipCycle,
} from './scholarships'

export const maxCourse = 160
export const maxChangeNote = 500

export interface PortalStatus {
  label: string
  tone: string
}

export interface PortalAward {
  status: PortalStatus
  start: string | null
  end: string | null
}

export interface PortalApplication {
  id: string
  version: number
  cycle: ScholarshipCycle
  course: string
  sentOn: string | null
  status: PortalStatus
  withGraduate: boolean
  award: PortalAward | null
}

export interface PortalAwardEvent {
  status: PortalStatus
  on: string
  reason: string
}

export interface NewApplication {
  cycle: string
  course: string
}

export interface ApplicationChange {
  course: string
  note: string
}

const shownAs: Record<ApplicationState, { label: string; tone: ApplicationState }> = {
  Draft: { label: 'Draft, not sent yet', tone: 'Draft' },
  Submitted: { label: 'Sent to KenyaHELP', tone: 'Submitted' },
  'Under Review': { label: 'Being reviewed', tone: 'Under Review' },
  'Decision Ready': { label: 'Being reviewed', tone: 'Under Review' },
  'Needs Information': { label: 'KenyaHELP needs more from you', tone: 'Needs Information' },
  Approved: { label: 'Approved', tone: 'Approved' },
  Declined: { label: 'Not approved', tone: 'Declined' },
  Withdrawn: { label: 'Withdrawn', tone: 'Withdrawn' },
}

const awardLabels: Record<AwardState, string> = {
  'Pending Activation': 'Approved, not started yet',
  Active: 'Active',
  'On Hold': 'On hold',
  Completed: 'Completed',
  Cancelled: 'Cancelled',
}

const withGraduateStates: readonly ApplicationState[] = ['Draft', 'Needs Information']

const applicationStatus = (state: ApplicationState): PortalStatus => ({
  label: shownAs[state].label,
  tone: applicationStateStyles[shownAs[state].tone],
})

const awardStatus = (state: AwardState): PortalStatus => ({ label: awardLabels[state], tone: awardStateStyles[state] })

const toPortal = (row: ScholarshipApplicationRow): PortalApplication => ({
  id: row.id,
  version: row.version,
  cycle: row.cycle,
  course: row.course,
  sentOn: row.received,
  status: applicationStatus(row.state),
  withGraduate: withGraduateStates.includes(row.state),
  award: row.award ? { status: awardStatus(row.award.state), start: row.award.start, end: row.award.end } : null,
})

const newestCycleFirst = (a: Pick<PortalApplication, 'cycle' | 'id'>, b: Pick<PortalApplication, 'cycle' | 'id'>) =>
  scholarshipCycles.indexOf(a.cycle) - scholarshipCycles.indexOf(b.cycle) || b.id.localeCompare(a.id)

export const myApplications = (graduateId: string): PortalApplication[] =>
  applicationsFor(graduateId).sort(newestCycleFirst).map(toPortal)

export function upsertPortalApplication(
  list: readonly PortalApplication[] | undefined,
  saved: PortalApplication,
): PortalApplication[] {
  const prev = list ?? []
  const exists = prev.some((a) => a.id === saved.id)
  const next = exists ? prev.map((a) => (a.id === saved.id ? saved : a)) : [...prev, saved]
  return next.sort(newestCycleFirst)
}

async function refreshPortalData(graduateId: string) {
  assertPortalGraduateAccess(graduateId)
  await Promise.all([refreshScholarships(), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  assertPortalGraduateAccess(graduateId)
}

export async function fetchMyApplications(graduateId: string): Promise<PortalApplication[]> {
  await refreshPortalData(graduateId)
  return myApplications(graduateId)
}

export const openCyclesFor = (applications: readonly Pick<PortalApplication, 'cycle'>[]): ScholarshipCycle[] => {
  const taken = new Set(applications.map((a) => a.cycle))
  return scholarshipCycles.filter((c) => cycleDetails[c].state === 'Open' && !taken.has(c))
}

export const cyclesOpenTo = (graduateId: string): ScholarshipCycle[] => openCyclesFor(applicationsFor(graduateId))

export const applicationSaveError = (err: unknown): string => {
  if (err instanceof ConflictError) return 'This application changed while you had it open, so nothing was saved. Close it and open it again.'
  if (err instanceof UserFacingError && err.message.trim()) return err.message.trim()
  return 'Your application could not be saved. Try again.'
}

const isCycle = (c: string): c is ScholarshipCycle => (scholarshipCycles as readonly string[]).includes(c)

const courseProblem = (course: string) => {
  if (!course.trim()) return 'Enter the course and the college or university.'
  if (course.trim().length > maxCourse) return `Keep the course under ${maxCourse} characters.`
  return null
}

export function newApplicationProblem(input: NewApplication) {
  if (!isCycle(input.cycle)) return 'Choose the scholarship cycle you are applying to.'
  return courseProblem(input.course)
}

export function changeProblem(input: ApplicationChange) {
  if (!input.note.trim()) return 'Say briefly what you changed, so the reviewers can see it.'
  if (input.note.trim().length > maxChangeNote) return `Keep the note under ${maxChangeNote} characters.`
  return courseProblem(input.course)
}

const refuse = (problem: string | null) => {
  if (problem) throw new UserFacingError(problem)
}

function ownApplication(graduateId: string, id: string) {
  const row = applicationsFor(graduateId).find((a) => a.id === id)
  if (!row) throw new UserFacingError('This application is not one of yours.')
  return row
}

function stillWithGraduate(graduateId: string, id: string, version: number) {
  const row = applicationsFor(graduateId).find((a) => a.id === id)
  if (!row) {
    const existing = applicationCase(id)
    if (existing && existing.graduateId === graduateId) {
      throw new UserFacingError('This application has been archived and cannot be changed.')
    }
    throw new UserFacingError('This application is not one of yours.')
  }
  if (row.version !== version) throw new ConflictError({ id: row.id, version: row.version, archivedAt: null })
  if (!withGraduateStates.includes(row.state)) throw new UserFacingError('This application is with KenyaHELP now, so it cannot be changed or sent again.')
  return row
}

/** Staff previewing a graduate's portal can read applications but never write them. */
async function refreshForWrite(graduateId: string) {
  assertPortalGraduateWrite(graduateId, 'portal.application.manage')
  await refreshPortalData(graduateId)
  assertPortalGraduateWrite(graduateId, 'portal.application.manage')
}

export async function startApplication(graduateId: string, input: NewApplication): Promise<PortalApplication> {
  await refreshForWrite(graduateId)
  if (!isPortalGraduate(graduateId)) throw new UserFacingError('Only graduates can apply for a scholarship.')
  refuse(newApplicationProblem(input))
  return toPortal(await createApplication({ graduateId, cycle: input.cycle as ScholarshipCycle, course: input.course.trim() }))
}

export async function changeApplication(graduateId: string, id: string, version: number, input: ApplicationChange): Promise<PortalApplication> {
  await refreshForWrite(graduateId)
  if (!isPortalGraduate(graduateId)) throw new UserFacingError('Only active graduates can change a scholarship application.')
  const row = stillWithGraduate(graduateId, id, version)
  refuse(changeProblem(input))
  const course = input.course.trim()
  return toPortal(await reviseApplication(id, version, { summary: input.note.trim(), material: course !== row.course, course }))
}

export async function sendApplication(graduateId: string, id: string, version: number): Promise<PortalApplication> {
  await refreshForWrite(graduateId)
  if (!isPortalGraduate(graduateId)) throw new UserFacingError('Only active graduates can send a scholarship application.')
  stillWithGraduate(graduateId, id, version)
  return toPortal(await submitApplication(id, version))
}

export async function fetchMyAwardHistory(graduateId: string, id: string): Promise<PortalAwardEvent[]> {
  await refreshPortalData(graduateId)
  return myAwardHistory(graduateId, id)
}

export function myAwardHistory(graduateId: string, id: string): PortalAwardEvent[] {
  ownApplication(graduateId, id)
  return awardHistory(id)
    .map((e, i) => ({ e, i }))
    .sort((a, b) => a.e.at.localeCompare(b.e.at) || a.i - b.i)
    .map(({ e }) => ({ status: awardStatus(e.state), on: e.at, reason: e.reason }))
}
