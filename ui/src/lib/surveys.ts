import { canReadBeneficiaryVia } from './authContext'
import { localTodayIso } from './dates'
import { addProfileActivity } from './beneficiaryProfileStore'
import { UserFacingError } from './errors'
import { isApiMode, isServerApiMode } from './apiMode'
import { beneficiaryStore, graduateBeneficiaries } from './beneficiaryList'
import { assertPortalGraduateAccess, assertPortalGraduateWrite, isPortalGraduate, portalGraduates } from './portal'
import { fetchServerSurveys, submitServerSurvey } from '@/features/portal/serverPortal'
import { loadedOnDemand } from './serverRecords'
import type { MutationOptions } from './apiClient'
import { ConflictError, createMockStore, type StoredRecord } from './mockStore'
import { teamMemberStore } from './teamMembers'

export interface SurveyQuestion {
  id: string
  text: string
  kind: 'scale' | 'text'
}

export interface SurveyInstrument {
  id: string
  version: number
  title: string
  questions: readonly SurveyQuestion[]
}

export const scaleChoices = ['1', '2', '3', '4', '5'] as const
export const maxAnswer = 1000

const instruments: readonly SurveyInstrument[] = [
  {
    id: 'INS-CHECKIN',
    version: 1,
    title: 'Graduate check-in',
    questions: [
      { id: 'work', text: 'How settled do you feel in your current work or study?', kind: 'scale' },
      { id: 'support', text: 'What support would help you most right now?', kind: 'text' },
    ],
  },
  {
    id: 'INS-CHECKIN',
    version: 2,
    title: 'Graduate check-in',
    questions: [
      { id: 'work', text: 'How settled do you feel in your current work or study?', kind: 'scale' },
      { id: 'goal', text: 'What is one goal you are working towards this term?', kind: 'text' },
      { id: 'support', text: 'What support would help you most right now?', kind: 'text' },
    ],
  },
  {
    id: 'INS-MENTOR',
    version: 1,
    title: 'Mentoring feedback',
    questions: [
      { id: 'useful', text: 'How useful were your mentoring sessions this term?', kind: 'scale' },
      { id: 'change', text: 'What would you change about mentoring?', kind: 'text' },
    ],
  },
]

export interface StoredAssignment extends StoredRecord {
  graduateId: string
  instrumentId: string
  instrumentVersion: number
  assignedOn: string
  due: string | null
  collectedOn: string | null
  answers: Readonly<Record<string, string>>
  privateNote: string | null
}

export interface PortalSurvey {
  id: string
  version: number
  instrument: SurveyInstrument
  assignedOn: string
  due: string | null
  collectedOn: string | null
  answers: Readonly<Record<string, string>>
}

const instrumentOf = (a: Pick<StoredAssignment, 'instrumentId' | 'instrumentVersion'>) => {
  const found = instruments.find((i) => i.id === a.instrumentId && i.version === a.instrumentVersion)
  if (!found) throw new UserFacingError('This survey version is no longer available.')
  return found
}

const months = ['2026-01', '2026-02', '2026-03', '2026-04', '2026-05', '2026-06', '2026-07', '2026-08', '2026-09', '2026-10', '2026-11']

function seedFor(graduateId: string, count: number, start: number): StoredAssignment[] {
  return months.slice(0, count).map((month, i) => {
    const mentoring = i % 4 === 3
    const version = mentoring ? 1 : i < 5 ? 1 : 2
    const collected = i < count - 2
    const instrument = instrumentOf({ instrumentId: mentoring ? 'INS-MENTOR' : 'INS-CHECKIN', instrumentVersion: version })
    return {
      id: `SV-${String(start + i).padStart(3, '0')}`,
      version: 1,
      archivedAt: null,
      graduateId,
      instrumentId: instrument.id,
      instrumentVersion: instrument.version,
      assignedOn: `${month}-02`,
      due: i === count - 1 ? null : `${month}-20`,
      collectedOn: collected ? `${month}-1${i % 9}` : null,
      answers: collected
        ? Object.fromEntries(instrument.questions.map((q) => [q.id, q.kind === 'scale' ? String(3 + (i % 3)) : 'Recorded in the mock data.']))
        : {},
      privateNote: i % 3 === 0 ? 'Staff note: follow up at the next mentoring call.' : null,
    }
  })
}

const seed = (): StoredAssignment[] => {
  const [first, second, third] = graduateBeneficiaries().map((b) => b.id)
  return [
    ...(first ? seedFor(first, 11, 1) : []),
    ...(second ? seedFor(second, 3, 20) : []),
    ...(third ? seedFor(third, 1, 30) : []),
  ]
}

const store = createMockStore<StoredAssignment>({
  key: 'surveyAssignments',
  revision: 1,
  seed: seed(),
  serverStore: loadedOnDemand<StoredAssignment>(),
  nextId: (taken) => {
    let n = taken.size + 1
    while (taken.has(`SV-${String(n).padStart(3, '0')}`)) n += 1
    return `SV-${String(n).padStart(3, '0')}`
  },
})

const toPortal = (a: StoredAssignment): PortalSurvey => ({
  id: a.id,
  version: a.version,
  instrument: instrumentOf(a),
  assignedOn: a.assignedOn,
  due: a.due,
  collectedOn: a.collectedOn,
  answers: a.answers,
})

export const surveyGraduates = portalGraduates

export const hydrateSurveys = () => store.hydrate()
export const refreshSurveys = () => store.refresh()
/** Zero unless staff can read this graduate's records, so delete-impact lists never leak a count. */
export const surveyCount = (graduateId: string) =>
  canReadBeneficiaryVia(['Beneficiaries'], graduateId) ? store.list().filter((a) => a.graduateId === graduateId).length : 0

export async function fetchSurveysFor(graduateId: string, signal?: AbortSignal): Promise<PortalSurvey[]> {
  assertPortalGraduateAccess(graduateId)
  if (isServerApiMode) return fetchServerSurveys(graduateId, signal)
  await Promise.all([store.refresh(), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  assertPortalGraduateAccess(graduateId)
  return surveysFor(graduateId)
}

export const surveysFor = (graduateId: string): PortalSurvey[] => {
  assertPortalGraduateAccess(graduateId)
  return store
    .list()
    .filter((a) => a.graduateId === graduateId && !a.archivedAt)
    .sort((a, b) => b.assignedOn.localeCompare(a.assignedOn) || b.id.localeCompare(a.id))
    .map(toPortal)
}

export function answerProblem(instrument: SurveyInstrument, answers: Readonly<Record<string, string>>) {
  for (const q of instrument.questions) {
    const answer = answers[q.id]?.trim() ?? ''
    if (!answer) return `Answer every question before sending. "${q.text}" has no answer.`
    if (q.kind === 'scale' && !(scaleChoices as readonly string[]).includes(answer)) return `Choose a number from 1 to 5 for "${q.text}".`
    if (answer.length > maxAnswer) return `Keep each answer under ${maxAnswer} characters.`
  }
  return null
}

export async function submitSurvey(
  graduateId: string,
  id: string,
  version: number,
  answers: Readonly<Record<string, string>>,
  { today = localTodayIso, idempotencyKey }: MutationOptions & { today?: () => string } = {},
): Promise<PortalSurvey> {
  assertPortalGraduateWrite(graduateId, 'portal.survey.submit')
  if (isServerApiMode) {
    const trimmed = Object.fromEntries(Object.entries(answers).map(([question, answer]) => [question, answer.trim()]))
    return submitServerSurvey(id, version, trimmed, idempotencyKey)
  }
  await Promise.all([store.refreshOne(id), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  assertPortalGraduateWrite(graduateId, 'portal.survey.submit')
  if (!isPortalGraduate(graduateId)) throw new UserFacingError('Only active graduates can submit surveys.')
  const current = store.get(id)
  if (!current || current.graduateId !== graduateId || current.archivedAt) throw new UserFacingError('This survey is not assigned to you.')
  if (current.version !== version) throw new ConflictError(current)
  if (current.collectedOn) throw new UserFacingError('Your answers to this survey were already sent.')
  const instrument = instrumentOf(current)
  const problem = answerProblem(instrument, answers)
  if (problem) throw new UserFacingError(problem)
  const kept = Object.fromEntries(instrument.questions.map((q) => [q.id, answers[q.id].trim()]))
  const collectedOn = today()
  const updated = await store.updateAsync(id, version, { answers: kept, collectedOn })
  const gradName = portalGraduates().find((g) => g.id === graduateId)?.name ?? 'Graduate'
  // Against a server the survey record is the source of truth; this browser-only copy would not be kept
  if (!isApiMode) {
    addProfileActivity(graduateId, {
      date: collectedOn,
      title: `Submitted ${instrument.title} survey (v${instrument.version})`,
      actor: gradName,
    })
  }
  return toPortal(updated)
}
