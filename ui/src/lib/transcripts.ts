import { canReadBeneficiaryVia } from './authContext'
import { formatDate, localTodayIso } from './dates'
import { addProfileActivity, addSelfServiceDocument, isBeneficiaryArchived } from './beneficiaryProfileStore'
import { UserFacingError } from './errors'
import { isApiMode, isServerApiMode } from './apiMode'
import { beneficiaryStore, graduateBeneficiaries } from './beneficiaryList'
import { assertPortalGraduateAccess, assertPortalGraduateWrite, isPortalGraduate, portalGraduates } from './portal'
import { fetchServerTranscripts } from '@/features/portal/serverPortal'
import { loadedOnDemand } from './serverRecords'
import { createMockStore, type StoredRecord } from './mockStore'
import { teamMemberStore } from './teamMembers'

export const transcriptPeriods = ['Term 1', 'Term 2', 'Term 3', 'Semester 1', 'Semester 2', 'Full year'] as const
export type TranscriptPeriod = (typeof transcriptPeriods)[number]
export type TranscriptStatus = 'RECEIVED' | 'VERIFIED' | 'RETURNED'

export const transcriptFileTypes: Readonly<Record<string, string>> = {
  'application/pdf': 'PDF',
  'image/jpeg': 'JPEG image',
  'image/png': 'PNG image',
}
export const transcriptAccept = Object.keys(transcriptFileTypes).join(',')
export const maxTranscriptBytes = 10 * 1024 * 1024
export const maxInstitution = 120
export const maxFileName = 160
export const transcriptUploadClosed = 'Transcripts cannot be uploaded here yet. Give your transcript to your KenyaHELP contact.'

export interface TranscriptFile {
  name: string
  size: number
  type: string
}

export interface StoredTranscript extends StoredRecord {
  graduateId: string
  institution: string
  year: number
  period: TranscriptPeriod
  file: TranscriptFile
  uploadedOn: string
  status: TranscriptStatus
  returnReason: string | null
  staffNote: string | null
}

export type PortalTranscript = Pick<
  StoredTranscript,
  'id' | 'version' | 'institution' | 'year' | 'period' | 'file' | 'uploadedOn' | 'status' | 'returnReason'
>

export interface TranscriptInput {
  institution: string
  year: number
  period: string
  file: TranscriptFile | null
}

const statusLabels: Record<TranscriptStatus, string> = {
  RECEIVED: 'Received, waiting for a check',
  VERIFIED: 'Checked by KenyaHELP',
  RETURNED: 'Returned to you',
}
export const transcriptStatusLabel = (s: TranscriptStatus) => statusLabels[s]

export const formatFileSize = (bytes: number) =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`

const id = (n: number) => `TR-${String(n).padStart(3, '0')}`

function seedFor(graduateId: string, count: number, start: number): StoredTranscript[] {
  return Array.from({ length: count }, (_, i) => {
    const year = 2021 + Math.floor(i / 2)
    const period: TranscriptPeriod = i % 2 === 0 ? 'Semester 1' : 'Semester 2'
    const status: TranscriptStatus = i === count - 1 ? 'RECEIVED' : i === count - 2 ? 'RETURNED' : 'VERIFIED'
    return {
      id: id(start + i),
      version: 1,
      archivedAt: null,
      graduateId,
      institution: 'Kenyatta University',
      year,
      period,
      file: { name: `transcript-${year}-${period.replace(' ', '-').toLowerCase()}.pdf`, size: 180_000 + i * 21_000, type: 'application/pdf' },
      uploadedOn: `${year}-${period === 'Semester 1' ? '05' : '11'}-1${i % 9}`,
      status,
      returnReason: status === 'RETURNED' ? 'The second page is missing. Upload all pages in one file.' : null,
      staffNote: i % 3 === 0 ? 'Staff note: grades match the college portal.' : null,
    }
  })
}

const seed = (): StoredTranscript[] => {
  const [first, second] = graduateBeneficiaries().map((b) => b.id)
  return [...(first ? seedFor(first, 11, 1) : []), ...(second ? seedFor(second, 2, 20) : [])]
}

const store = createMockStore<StoredTranscript>({
  key: 'transcripts',
  revision: 1,
  seed: seed(),
  serverStore: loadedOnDemand<StoredTranscript>(),
  nextId: (taken) => {
    let n = taken.size + 1
    while (taken.has(id(n))) n += 1
    return id(n)
  },
})

const toPortal = (t: StoredTranscript): PortalTranscript => ({
  id: t.id,
  version: t.version,
  institution: t.institution,
  year: t.year,
  period: t.period,
  file: { ...t.file },
  uploadedOn: t.uploadedOn,
  status: t.status,
  returnReason: t.returnReason,
})

export const transcriptGraduates = portalGraduates

const mine = (graduateId: string) => store.list().filter((t) => t.graduateId === graduateId && !t.archivedAt)

export const hydrateTranscripts = () => store.hydrate()
export const refreshTranscripts = () => store.refresh()
/** Zero unless staff can read this graduate's records, so delete-impact lists never leak a count. */
export const transcriptCount = (graduateId: string) =>
  canReadBeneficiaryVia(['Beneficiaries'], graduateId) ? store.list().filter((t) => t.graduateId === graduateId).length : 0

export async function fetchTranscriptsFor(graduateId: string, signal?: AbortSignal): Promise<PortalTranscript[]> {
  assertPortalGraduateAccess(graduateId)
  if (isServerApiMode) return fetchServerTranscripts(graduateId, signal)
  await Promise.all([store.refresh(), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  return transcriptsFor(graduateId)
}

export function transcriptsFor(graduateId: string): PortalTranscript[] {
  assertPortalGraduateAccess(graduateId)
  return mine(graduateId)
    .sort((a, b) => b.year - a.year || b.uploadedOn.localeCompare(a.uploadedOn) || b.id.localeCompare(a.id))
    .map(toPortal)
}

const isPeriod = (p: string): p is TranscriptPeriod => (transcriptPeriods as readonly string[]).includes(p)

export function transcriptProblem(graduateId: string, input: TranscriptInput, today: () => string = localTodayIso) {
  const thisYear = Number(today().slice(0, 4))
  if (!input.institution.trim()) return 'Enter the name of your school or college.'
  if (input.institution.trim().length > maxInstitution) return `Keep the institution name under ${maxInstitution} characters.`
  if (!Number.isInteger(input.year) || input.year < 2000 || input.year > thisYear) return `Choose a year from 2000 to ${thisYear}.`
  if (!isPeriod(input.period)) return 'Choose the term or semester this transcript covers.'
  if (!input.file) return 'Choose the transcript file to upload.'
  if (!input.file.name.trim()) return 'The selected transcript file must have a filename.'
  if (!Object.prototype.hasOwnProperty.call(transcriptFileTypes, input.file.type)) {
    return 'Upload the transcript as a PDF, JPEG or PNG file.'
  }
  if (!Number.isFinite(input.file.size) || input.file.size <= 0) {
    return 'This file is empty. Choose the transcript file again.'
  }
  if (input.file.size > maxTranscriptBytes) return `This file is ${formatFileSize(input.file.size)}. Upload a file of 10 MB or less.`
  const taken = mine(graduateId).find((t) => t.year === input.year && t.period === input.period && t.status !== 'RETURNED')
  if (taken) return `You already uploaded a transcript for ${input.period} ${input.year}. Its status is: ${transcriptStatusLabel(taken.status)}.`
  return null
}

export async function uploadTranscript(graduateId: string, input: TranscriptInput, today: () => string = localTodayIso): Promise<PortalTranscript> {
  assertPortalGraduateWrite(graduateId, 'portal.transcript.upload')
  // Sending only the file's name would tell the graduate that KenyaHELP has a file it never received
  if (isServerApiMode) throw new UserFacingError(transcriptUploadClosed)
  await Promise.all([store.refresh(), beneficiaryStore.refresh(), teamMemberStore.refresh()])
  assertPortalGraduateWrite(graduateId, 'portal.transcript.upload')
  if (!isPortalGraduate(graduateId)) throw new UserFacingError('Only graduates can upload transcripts.')
  if (isBeneficiaryArchived(graduateId)) {
    throw new UserFacingError('This graduate record is archived. Restore it before uploading transcripts.')
  }
  const problem = transcriptProblem(graduateId, input, today)
  if (problem || !input.file || !isPeriod(input.period)) throw new UserFacingError(problem ?? 'This transcript could not be uploaded.')
  const { name, size, type } = input.file
  const safeName = Array.from(name, (ch) => (ch === '/' || ch === '\\' || ch.charCodeAt(0) <= 0x1f ? '_' : ch)).join('').trim().slice(0, maxFileName)
  const uploadedOn = today()
  const created = await store.createAsync({
    graduateId,
    institution: input.institution.trim(),
    year: input.year,
    period: input.period,
    file: { name: safeName, size, type },
    uploadedOn,
    status: 'RECEIVED',
    returnReason: null,
    staffNote: null,
  })
  const gradName = portalGraduates().find((g) => g.id === graduateId)?.name ?? 'Graduate'
  // Against a server the upload record is the source of truth; these browser-only copies would not be kept
  if (!isApiMode) {
    addSelfServiceDocument(graduateId, {
      name: `${input.period} ${input.year} Transcript (${input.institution.trim()})`,
      category: 'Academic',
      uploadedBy: gradName,
      date: formatDate(uploadedOn),
      size: formatFileSize(size),
    })
    addProfileActivity(graduateId, {
      date: uploadedOn,
      title: `Uploaded ${input.period} ${input.year} transcript`,
      actor: gradName,
      detail: `${input.institution.trim()} — ${safeName}`,
    })
  }
  return toPortal(created)
}
