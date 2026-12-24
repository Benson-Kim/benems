import { serverRequest } from '@/lib/apiClient'
import { isServerApiMode } from '@/lib/apiMode'
import { beneficiaryContext } from '@/lib/beneficiaryProfileStore'
import { formatDate, isoOfDisplay } from '@/lib/dates'
import {
  addAcademicRecord,
  canReadEducationOf,
  deleteAcademicRecord,
  deleteObservation,
  listAcademicRecords,
  listEducationHistory,
  showEducation,
  updateAcademicRecord,
  upsertObservation,
} from '@/lib/educationStore'
import type { AcademicRecord, HistoryEntry, Observation, ObservationStatus, ObservationType } from '@/lib/educationTypes'
import { assertAllowed, canAccessSection } from '@/lib/permissions'
import { beginLoad, explainStale, filled, getAll, localDay, localTime, seg } from '@/lib/serverRecords'
import { signedInUser } from '@/lib/session'

/** Academic saves for the screens: kept in this browser in the demo, sent to the server otherwise. */

interface RecordRow {
  id: string
  version: number
  academic_year: string
  term: string
  level: string
  recorded_on: string
  subjects_recorded: number
  average_grade: string
  grade_label: string
  grade_points: string | null
  position: number | null
  total_in_class: number | null
  notes: string
  is_withdrawn: boolean
  change_reason: string
  recorded_by_name: string
  created_at: string
}

type ObservationAudience = 'teachers' | 'staff' | 'guardian'

interface ObservationRow {
  id: string
  version: number
  academic_year: string | null
  term: string | null
  tone: ObservationType
  title: string
  description: string
  category: string
  subject: string
  audience: ObservationAudience
  observed_on: string
  author_id: string
  author_name: string
  created_at: string
}

const audiences: Readonly<Record<string, ObservationAudience>> = {
  'Visible to Teachers': 'teachers',
  'Visible to Staff Only': 'staff',
  'Visible to Guardian': 'guardian',
}

const statusOf: Readonly<Record<ObservationType, ObservationStatus>> = {
  positive: 'Positive',
  'needs-attention': 'Needs Attention',
  neutral: 'Neutral',
}

const toRecord = (row: RecordRow, beneficiaryId: string): AcademicRecord => ({
  id: row.id,
  version: row.version,
  beneficiaryId,
  academicYear: row.academic_year,
  level: row.level,
  term: row.term,
  recordDate: formatDate(row.recorded_on),
  recordedBy: row.recorded_by_name || 'Staff',
  subjectsRecorded: row.subjects_recorded,
  averageGrade: row.average_grade || '—',
  gradeLabel: row.grade_label,
  gradePoints: row.grade_points === null ? null : Number(row.grade_points),
  position: row.position ?? 0,
  totalInClass: row.total_in_class ?? 0,
  notes: filled(row.notes),
})

const toObservation = (row: ObservationRow): Observation => ({
  id: row.id,
  version: row.version,
  type: row.tone,
  status: statusOf[row.tone],
  title: row.title,
  description: row.description,
  author: row.author_name,
  authorId: row.author_id,
  date: formatDate(row.observed_on),
  time: localTime(row.created_at),
  observationType: filled(row.category),
  subject: filled(row.subject),
  visibility: Object.keys(audiences).find((label) => audiences[label] === row.audience),
})

const recordsPath = (beneficiaryId: string) => `/education/${seg(beneficiaryId)}/records`
const observationsPath = (beneficiaryId: string) => `/beneficiaries/${seg(beneficiaryId)}/observations`

/** Reads one beneficiary's terms and observations from the server into the store the education screens show. */
export async function loadEducation(beneficiaryId: string, signal?: AbortSignal): Promise<void> {
  if (!isServerApiMode || !canReadEducationOf(beneficiaryId)) return
  const isNewest = beginLoad(recordsPath(beneficiaryId))
  const [records, observations] = await Promise.all([
    getAll<RecordRow>(recordsPath(beneficiaryId), {}, signal),
    getAll<ObservationRow>(observationsPath(beneficiaryId), {}, signal),
  ])
  if (!isNewest()) return
  showEducation(
    beneficiaryId,
    records.map((row) => toRecord(row, beneficiaryId)),
    // Correcting a term gives it a new id, so observations follow the year and term
    Object.fromEntries(
      records.map((record) => [
        record.id,
        observations.filter((o) => o.academic_year === record.academic_year && o.term === record.term).map(toObservation),
      ]),
    ),
  )
}

async function change<T>(beneficiaryId: string, action: 'beneficiary.edit' | 'education.record', send: () => Promise<T>): Promise<T> {
  assertAllowed(signedInUser, action, beneficiaryContext(beneficiaryId))
  return explainStale(send, () => loadEducation(beneficiaryId))
}

export interface RecordSave {
  /** Missing for a term that was not recorded before. */
  replaces?: AcademicRecord
  /** Kept with a correction; the demo has no place for it. */
  reason: string
  idempotencyKey?: string
}

/** Returns the id to open next: a correction on the server is a new version with its own id. */
export async function saveAcademicRecord(beneficiaryId: string, record: AcademicRecord, { replaces, reason, idempotencyKey }: RecordSave): Promise<string> {
  if (!isServerApiMode) {
    if (!replaces) return addAcademicRecord(record, beneficiaryId)[0].id
    updateAcademicRecord(replaces.id, record, beneficiaryId, signedInUser.name)
    return replaces.id
  }
  const results = {
    level: record.level,
    recorded_on: isoOfDisplay(record.recordDate) || null,
    subjects_recorded: record.subjectsRecorded,
    average_grade: record.averageGrade === '—' ? '' : record.averageGrade,
    grade_label: record.gradeLabel,
    grade_points: record.gradePoints === null ? null : String(record.gradePoints),
    position: record.position || null,
    total_in_class: record.totalInClass || null,
    notes: record.notes ?? '',
  }
  const path = recordsPath(beneficiaryId)
  const saved = await change(beneficiaryId, 'beneficiary.edit', () =>
    replaces
      ? serverRequest<RecordRow>(`${path}/${seg(replaces.id)}/correct`, {
          method: 'POST',
          version: replaces.version,
          body: { ...results, reason },
          idempotencyKey,
        })
      : serverRequest<RecordRow>(path, {
          method: 'POST',
          body: { ...results, academic_year: record.academicYear, term: record.term },
          idempotencyKey,
        }),
  )
  return saved.id
}

/** The demo deletes the term; the server withdraws it, so what was recorded stays readable. */
export async function removeAcademicRecord(beneficiaryId: string, record: AcademicRecord, reason: string, idempotencyKey?: string): Promise<void> {
  if (!isServerApiMode) {
    deleteAcademicRecord(record.id, beneficiaryId)
    return
  }
  await change(beneficiaryId, 'beneficiary.edit', () =>
    serverRequest(`${recordsPath(beneficiaryId)}/${seg(record.id)}/withdraw`, { method: 'POST', version: record.version, body: { reason }, idempotencyKey }),
  )
}

/** Where one beneficiary's terms are listed: someone without the Beneficiaries section has only the Education page. */
export const educationHref = (beneficiaryId: string): string =>
  isServerApiMode && !canAccessSection(signedInUser, 'Beneficiaries')
    ? `/education?beneficiary=${encodeURIComponent(beneficiaryId)}`
    : `/beneficiaries/${encodeURIComponent(beneficiaryId)}?tab=education`

/** The id the server uses for this term at the moment: a correction, by anyone, gives the term a new one. */
export const currentRecordId = (beneficiaryId: string, record: AcademicRecord): string =>
  (canReadEducationOf(beneficiaryId) &&
    listAcademicRecords(beneficiaryId).find((r) => r.academicYear === record.academicYear && r.term === record.term)?.id) ||
  record.id

export async function saveObservation(beneficiaryId: string, recordId: string, observation: Observation, idempotencyKey?: string): Promise<void> {
  if (!isServerApiMode) {
    upsertObservation(recordId, observation, beneficiaryId)
    return
  }
  const body = {
    academic_record_id: recordId,
    tone: observation.type,
    title: observation.title,
    description: observation.description,
    category: observation.observationType ?? '',
    subject: observation.subject ?? '',
    // An unknown choice falls to staff, never to a guardian
    audience: audiences[observation.visibility ?? ''] ?? 'staff',
    observed_on: isoOfDisplay(observation.date) || null,
  }
  await change(beneficiaryId, 'education.record', () => serverRequest(observationsPath(beneficiaryId), { method: 'POST', body, idempotencyKey }))
}

export async function removeObservation(
  beneficiaryId: string,
  recordId: string,
  observation: Observation,
  reason: string,
  idempotencyKey?: string,
): Promise<void> {
  if (!isServerApiMode) {
    deleteObservation(recordId, observation.id, beneficiaryId)
    return
  }
  await change(beneficiaryId, 'education.record', () =>
    serverRequest(`${observationsPath(beneficiaryId)}/${seg(observation.id)}/archive`, {
      method: 'POST',
      version: observation.version,
      body: { reason },
      idempotencyKey,
    }),
  )
}

export async function fetchRecordHistory(beneficiaryId: string, recordId: string, signal?: AbortSignal): Promise<HistoryEntry[]> {
  if (!isServerApiMode) return listEducationHistory(recordId, beneficiaryId)
  if (!canReadEducationOf(beneficiaryId)) return []
  const versions = await getAll<RecordRow>(`${recordsPath(beneficiaryId)}/${seg(recordId)}/versions`, {}, signal)
  return versions.map((row) => ({
    id: row.id,
    date: formatDate(localDay(row.created_at)),
    time: localTime(row.created_at),
    action: row.version === 1 ? 'Academic Record Created' : row.is_withdrawn ? 'Academic Record Withdrawn' : 'Academic Record Corrected',
    performedBy: row.recorded_by_name || 'Staff',
    performedByRole: 'Staff',
    details: row.change_reason || `${row.level} · ${row.term} · ${row.academic_year}`,
    icon: row.version === 1 ? 'created' : 'edited',
  }))
}
