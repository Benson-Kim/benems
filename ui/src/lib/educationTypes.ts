export interface AcademicRecord {
  id: string
  /** Set on records from the server, which refuses a change to an older version. */
  version?: number
  beneficiaryId?: string
  academicYear: string
  level: string
  term: string
  recordDate: string
  recordedBy: string
  subjectsRecorded: number
  averageGrade: string
  gradeLabel: string
  gradePoints: number | null
  /** Zero when the position or class size was not recorded. */
  position: number
  totalInClass: number
  notes?: string
  isCurrent?: boolean
}

export const gradePointsText = (r: Pick<AcademicRecord, 'gradePoints'>): string => r.gradePoints?.toFixed(1) ?? '—'
export const positionText = (r: Pick<AcademicRecord, 'position' | 'totalInClass'>): string =>
  r.position ? `${r.position} of ${r.totalInClass || '—'}` : '—'

export interface Subject {
  id: string
  name: string
  score: number
  grade: string
  gradePoints: number
}

export interface TeacherComment {
  id: string
  teacherName: string
  initials: string
  avatarColor: string
  role: string
  comment: string
  date: string
  time: string
  isLatest?: boolean
}

export type ObservationType = 'positive' | 'needs-attention' | 'neutral'
export type ObservationStatus = 'Positive' | 'Needs Attention' | 'Neutral'

export interface Observation {
  id: string
  version?: number
  type: ObservationType
  status: ObservationStatus
  title: string
  description: string
  author: string
  /** The author's account, from the server only. */
  authorId?: string
  date: string
  time: string
  observationType?: string
  subject?: string
  visibility?: string
  attachmentName?: string
}

export interface HistoryEntry {
  id: string
  date: string
  time: string
  action: string
  performedBy: string
  performedByRole: string
  details: string
  icon: 'created' | 'edited' | 'comment' | 'observation' | 'report-card'
}

export type EducationDocumentCategory = 'Report Card' | 'Termly Report' | 'Certificate' | 'Transcript' | 'Other'

export interface EducationDocument {
  id: string
  name: string
  category: EducationDocumentCategory
  uploadedBy: string
  date: string
  size: string
  description?: string
}

export type ImportTarget = 'records' | 'subjects'
