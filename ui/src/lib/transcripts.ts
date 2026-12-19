import { todayIso } from './dates'
import { UserFacingError } from './errors'
import { graduateRows } from './graduates'
import { isPortalGraduate, portalGraduates } from './portal'
import { createMockStore, type StoredRecord } from './mockStore'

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
  const [first, second] = graduateRows().map((g) => g.id)
  return [...(first ? seedFor(first, 11, 1) : []), ...(second ? seedFor(second, 2, 20) : [])]
}

const store = createMockStore<StoredTranscript>({
  key: 'transcripts',
  revision: 1,
  seed: seed(),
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

export const transcriptsFor = (graduateId: string): PortalTranscript[] =>
  mine(graduateId)
    .sort((a, b) => b.year - a.year || b.uploadedOn.localeCompare(a.uploadedOn) || b.id.localeCompare(a.id))
    .map(toPortal)

const isPeriod = (p: string): p is TranscriptPeriod => (transcriptPeriods as readonly string[]).includes(p)

export function transcriptProblem(graduateId: string, input: TranscriptInput, today: () => string = todayIso) {
  const thisYear = Number(today().slice(0, 4))
  if (!input.institution.trim()) return 'Enter the name of your school or college.'
  if (input.institution.trim().length > maxInstitution) return `Keep the institution name under ${maxInstitution} characters.`
  if (!Number.isInteger(input.year) || input.year < 2000 || input.year > thisYear) return `Choose a year from 2000 to ${thisYear}.`
  if (!isPeriod(input.period)) return 'Choose the term or semester this transcript covers.'
  if (!input.file) return 'Choose the transcript file to upload.'
  if (!transcriptFileTypes[input.file.type]) return 'Upload the transcript as a PDF, JPEG or PNG file.'
  if (input.file.size <= 0) return 'This file is empty. Choose the transcript file again.'
  if (input.file.size > maxTranscriptBytes) return `This file is ${formatFileSize(input.file.size)}. Upload a file of 10 MB or less.`
  const taken = mine(graduateId).find((t) => t.year === input.year && t.period === input.period && t.status !== 'RETURNED')
  if (taken) return `You already uploaded a transcript for ${input.period} ${input.year}. Its status is: ${transcriptStatusLabel(taken.status)}.`
  return null
}

export function uploadTranscript(graduateId: string, input: TranscriptInput, today: () => string = todayIso): PortalTranscript {
  if (!isPortalGraduate(graduateId)) throw new UserFacingError('Only graduates can upload transcripts.')
  const problem = transcriptProblem(graduateId, input, today)
  if (problem || !input.file || !isPeriod(input.period)) throw new UserFacingError(problem ?? 'This transcript could not be uploaded.')
  const { name, size, type } = input.file
  return toPortal(
    store.create({
      graduateId,
      institution: input.institution.trim(),
      year: input.year,
      period: input.period,
      file: { name: name.slice(0, maxFileName), size, type },
      uploadedOn: today(),
      status: 'RECEIVED',
      returnReason: null,
      staffNote: null,
    }),
  )
}
