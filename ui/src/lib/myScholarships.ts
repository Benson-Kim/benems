import { UserFacingError } from './errors'
import { isPortalGraduate } from './portal'
import {
  applicationsFor,
  applicationStateStyles,
  awardHistory,
  awardStateStyles,
  createApplication,
  cycleDetails,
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

const newestCycleFirst = (a: ScholarshipApplicationRow, b: ScholarshipApplicationRow) =>
  scholarshipCycles.indexOf(a.cycle) - scholarshipCycles.indexOf(b.cycle) || b.id.localeCompare(a.id)

export const myApplications = (graduateId: string): PortalApplication[] =>
  applicationsFor(graduateId).sort(newestCycleFirst).map(toPortal)

export const cyclesOpenTo = (graduateId: string): ScholarshipCycle[] => {
  const taken = new Set(applicationsFor(graduateId).map((a) => a.cycle))
  return scholarshipCycles.filter((c) => cycleDetails[c].state === 'Open' && !taken.has(c))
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

function stillWithGraduate(graduateId: string, id: string) {
  const row = ownApplication(graduateId, id)
  if (!withGraduateStates.includes(row.state)) throw new UserFacingError('This application is with KenyaHELP now, so it cannot be changed or sent again.')
  return row
}

export async function startApplication(graduateId: string, input: NewApplication): Promise<PortalApplication> {
  if (!isPortalGraduate(graduateId)) throw new UserFacingError('Only graduates can apply for a scholarship.')
  refuse(newApplicationProblem(input))
  return toPortal(await createApplication({ graduateId, cycle: input.cycle as ScholarshipCycle, course: input.course.trim() }, graduateId))
}

export async function changeApplication(graduateId: string, id: string, version: number, input: ApplicationChange): Promise<PortalApplication> {
  const row = stillWithGraduate(graduateId, id)
  refuse(changeProblem(input))
  const course = input.course.trim()
  return toPortal(await reviseApplication(id, version, { summary: input.note.trim(), material: course !== row.course, course }, graduateId))
}

export async function sendApplication(graduateId: string, id: string, version: number): Promise<PortalApplication> {
  stillWithGraduate(graduateId, id)
  return toPortal(await submitApplication(id, version, graduateId))
}

export function myAwardHistory(graduateId: string, id: string): PortalAwardEvent[] {
  ownApplication(graduateId, id)
  return awardHistory(id)
    .map((e, i) => ({ e, i }))
    .sort((a, b) => a.e.at.localeCompare(b.e.at) || a.i - b.i)
    .map(({ e }) => ({ status: awardStatus(e.state), on: e.at, reason: e.reason }))
}
