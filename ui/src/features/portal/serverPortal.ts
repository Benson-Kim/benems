import { serverRequest } from '@/lib/apiClient'
import { ownGraduateIdOf } from '@/features/portal/ownGraduate'
import { getAll, localDay, seg } from '@/lib/serverRecords'
import { signedInUser } from '@/lib/session'
import type { PortalSurvey, SurveyQuestion } from '@/lib/surveys'
import type { PortalTranscript, TranscriptPeriod, TranscriptStatus } from '@/lib/transcripts'

interface SurveyRow {
  id: string
  version: number
  instrument_id: string
  instrument_version: number
  title: string
  questions: SurveyQuestion[]
  assigned_on: string
  due_on: string | null
  answers: Record<string, string>
  submitted_at: string | null
}

interface TranscriptRow {
  id: string
  version: number
  institution: string
  year: number
  period: TranscriptPeriod
  file_name: string
  file_size: number
  file_type: string
  uploaded_on: string
  status: 'received' | 'verified' | 'returned'
  return_reason: string
}

const toSurvey = (row: SurveyRow): PortalSurvey => ({
  id: row.id,
  version: row.version,
  instrument: { id: row.instrument_id, version: row.instrument_version, title: row.title, questions: row.questions },
  assignedOn: row.assigned_on,
  due: row.due_on,
  collectedOn: row.submitted_at ? localDay(row.submitted_at) : null,
  answers: row.answers,
})

const statuses: Readonly<Record<TranscriptRow['status'], TranscriptStatus>> = {
  received: 'RECEIVED',
  verified: 'VERIFIED',
  returned: 'RETURNED',
}

const toTranscript = (row: TranscriptRow): PortalTranscript => ({
  id: row.id,
  version: row.version,
  institution: row.institution,
  year: row.year,
  period: row.period,
  file: { name: row.file_name, size: row.file_size, type: row.file_type },
  uploadedOn: row.uploaded_on,
  status: statuses[row.status],
  returnReason: row.return_reason || null,
})

const isOwn = (graduateId: string) => ownGraduateIdOf(signedInUser.memberId) === graduateId

/** A graduate reads their own rows; staff previewing the portal read them as staff, under their own authority. */
const readRows = <T>(own: string, staff: string, graduateId: string, signal?: AbortSignal): Promise<T[]> =>
  isOwn(graduateId) ? getAll<T>(own, {}, signal) : getAll<T>(staff, { beneficiary_id: graduateId }, signal)

export const fetchServerSurveys = async (graduateId: string, signal?: AbortSignal): Promise<PortalSurvey[]> =>
  (await readRows<SurveyRow>('/me/surveys', '/surveys', graduateId, signal)).map(toSurvey)

export const fetchServerTranscripts = async (graduateId: string, signal?: AbortSignal): Promise<PortalTranscript[]> =>
  (await readRows<TranscriptRow>('/me/transcripts', '/transcripts', graduateId, signal)).map(toTranscript)

export const submitServerSurvey = async (
  id: string,
  version: number,
  answers: Readonly<Record<string, string>>,
  idempotencyKey?: string,
): Promise<PortalSurvey> =>
  toSurvey(await serverRequest<SurveyRow>(`/me/surveys/${seg(id)}/submit`, { method: 'POST', version, body: { answers }, idempotencyKey }))
