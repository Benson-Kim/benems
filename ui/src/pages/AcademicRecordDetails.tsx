import { useState } from 'react'
import { ArrowLeft, Pencil, MoreVertical, UploadCloud, FileEdit, Trash2, ChevronDown } from 'lucide-react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { BeneficiaryHeader } from '@/components/beneficiary/BeneficiaryHeader'
import { Tabs } from '@/components/ui/Tabs'
import { Menu } from '@/components/ui/Menu'
import { SubjectsGradesTab } from '@/components/education/SubjectsGradesTab'
import { TeacherCommentsTab } from '@/components/education/TeacherCommentsTab'
import { ObservationsTab } from '@/components/education/ObservationsTab'
import { HistoryTab } from '@/components/education/HistoryTab'
import { DocumentsTab } from '@/components/education/DocumentsTab'
import { UploadEducationDocumentModal } from '@/components/education/UploadEducationDocumentModal'
import { ViewEducationDocumentPanel } from '@/components/education/ViewEducationDocumentPanel'
import { DeleteEducationDocumentModal } from '@/components/education/DeleteEducationDocumentModal'
import { TeacherCommentPanel } from '@/components/education/TeacherCommentPanel'
import { ViewCommentPanel } from '@/components/education/ViewCommentPanel'
import { DeleteCommentModal } from '@/components/education/DeleteCommentModal'
import { ViewObservationPanel } from '@/components/education/ViewObservationPanel'
import { DuplicateObservationPanel } from '@/components/education/DuplicateObservationPanel'
import { DeleteObservationModal } from '@/components/education/DeleteObservationModal'
import { DeleteRecordModal } from '@/components/education/DeleteRecordModal'
import { beneficiary } from '@/lib/familyData'
import {
  academicRecords,
  subjects as seedSubjects,
  teacherComments as seedComments,
  observations as seedObservations,
  historyEntries,
  educationDocuments as seedDocuments,
} from '@/lib/educationData'
import type { EducationDocument, Observation, TeacherComment } from '@/lib/educationTypes'

const subTabs = [
  { value: 'subjects', label: 'Subjects & Grades' },
  { value: 'comments', label: 'Teacher Comments' },
  { value: 'observations', label: 'Observations' },
  { value: 'history', label: 'History' },
  { value: 'documents', label: 'Documents' },
]

export function AcademicRecordDetails() {
  const { recordId } = useParams()
  return <AcademicRecordDetailsContent key={recordId} recordId={recordId} />
}

function AcademicRecordDetailsContent({ recordId }: { recordId?: string }) {
  const navigate = useNavigate()
  const location = useLocation()
  const record = academicRecords.find((r) => r.id === recordId) ?? academicRecords[0]

  const navState = location.state as { tab?: string; newDocument?: EducationDocument } | null
  const initialTab = navState?.tab ?? 'subjects'
  const [subTab, setSubTab] = useState(initialTab)

  const [comments, setComments] = useState(seedComments)
  const [observations, setObservations] = useState(seedObservations)
  const [documents, setDocuments] = useState(() =>
    navState?.newDocument ? [navState.newDocument, ...seedDocuments] : seedDocuments,
  )

  const [commentPanel, setCommentPanel] = useState<{ mode: 'add' | 'edit'; comment: TeacherComment | null } | null>(null)
  const [viewComment, setViewComment] = useState<TeacherComment | null>(null)
  const [deleteComment, setDeleteComment] = useState<TeacherComment | null>(null)

  const [viewObservation, setViewObservation] = useState<Observation | null>(null)
  const [duplicateObservation, setDuplicateObservation] = useState<Observation | null>(null)
  const [deleteObservation, setDeleteObservation] = useState<Observation | null>(null)

  const [uploadDocumentOpen, setUploadDocumentOpen] = useState(false)
  const [viewDocument, setViewDocument] = useState<EducationDocument | null>(null)
  const [deleteDocument, setDeleteDocument] = useState<EducationDocument | null>(null)

  const [deleteRecord, setDeleteRecord] = useState(false)

  const backToHistory = () => navigate('/?tab=education')

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <button
        onClick={backToHistory}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-action hover:text-action-hover"
      >
        <ArrowLeft className="size-4" /> Back to Academic History
      </button>

      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">Academic Record Details</h1>
          <p className="text-sm text-ink-soft">Detailed academic performance for this term/record.</p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            onClick={() => navigate(`/education/${record.id}/edit`)}
            className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3.5 py-2 text-sm font-medium text-ink hover:bg-surface-muted"
          >
            <Pencil className="size-4" /> Edit Record
          </button>
          <Menu
            trigger={
              <button className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-2 text-sm font-medium text-ink hover:bg-surface-muted">
                <MoreVertical className="size-4" /> Actions <ChevronDown className="size-3.5" />
              </button>
            }
            items={[
              { label: 'Upload Report Card', icon: UploadCloud, onClick: () => navigate(`/education/${record.id}/upload-report-card`) },
              { label: 'Add Observation', icon: FileEdit, onClick: () => navigate(`/education/${record.id}/observations/new`) },
              { label: 'Delete Record', icon: Trash2, onClick: () => setDeleteRecord(true), variant: 'danger', divider: true },
            ]}
          />
        </div>
      </div>

      <BeneficiaryHeader
        name={beneficiary.name}
        initials={beneficiary.initials}
        status={beneficiary.status}
        typeBadge={beneficiary.typeBadge}
        id={beneficiary.id}
        info={beneficiary.info}
        showActions={false}
      />

      <div className="space-y-5">
        <div className="rounded-xl border border-line bg-surface p-5">
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <p className="text-base font-semibold text-ink">
              {record.level} &middot; {record.term} &middot; {record.academicYear}
            </p>
            {record.isCurrent && (
              <span className="rounded-full bg-success/10 px-2.5 py-0.5 text-xs font-medium text-success">
                Current Record
              </span>
            )}
          </div>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-5">
            <div>
              <p className="text-xs text-ink-soft">Average Grade</p>
              <p className="text-lg font-bold text-ink">{record.averageGrade}</p>
              <p className="text-xs text-ink-soft">{record.gradeLabel}</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Grade Points</p>
              <p className="text-lg font-bold text-ink">{record.gradePoints.toFixed(1)} / {record.subjectsRecorded}</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Position</p>
              <p className="text-lg font-bold text-ink">{record.position} of {record.totalInClass}</p>
              <p className="text-xs text-ink-soft">In Class</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Subjects Recorded</p>
              <p className="text-lg font-bold text-ink">{record.subjectsRecorded}</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Record Date</p>
              <p className="text-lg font-bold text-ink">{record.recordDate}</p>
              <p className="text-xs text-ink-soft">Recorded by {record.recordedBy}</p>
            </div>
          </div>
        </div>

        <Tabs items={subTabs} value={subTab} onChange={setSubTab} />

        {subTab === 'subjects' && <SubjectsGradesTab subjects={seedSubjects} />}

        {subTab === 'comments' && (
          <TeacherCommentsTab
            comments={comments}
            onAddComment={() => setCommentPanel({ mode: 'add', comment: null })}
            onViewDetails={(c) => setViewComment(c)}
            onEdit={(c) => setCommentPanel({ mode: 'edit', comment: c })}
            onCopy={(c) => navigator.clipboard?.writeText(c.comment)}
            onDelete={(c) => setDeleteComment(c)}
          />
        )}

        {subTab === 'observations' && (
          <ObservationsTab
            observations={observations}
            onAddObservation={() => navigate(`/education/${record.id}/observations/new`)}
            onViewDetails={(o) => setViewObservation(o)}
            onEdit={(o) => navigate(`/education/${record.id}/observations/new`, { state: { observation: o } })}
            onDuplicate={(o) => setDuplicateObservation(o)}
            onDelete={(o) => setDeleteObservation(o)}
          />
        )}

        {subTab === 'history' && <HistoryTab entries={historyEntries} />}

        {subTab === 'documents' && (
          <DocumentsTab
            documents={documents}
            onUpload={() => setUploadDocumentOpen(true)}
            onView={(d) => setViewDocument(d)}
            onDelete={(d) => setDeleteDocument(d)}
          />
        )}
      </div>

      <TeacherCommentPanel
        open={!!commentPanel}
        editing={commentPanel?.comment ?? null}
        onClose={() => setCommentPanel(null)}
        onSave={({ teacherName, role, comment }) => {
          const editingComment = commentPanel?.mode === 'edit' ? commentPanel.comment : null
          if (editingComment) {
            setComments((prev) =>
              prev.map((c) => (c.id === editingComment.id ? { ...c, teacherName, role, comment } : c)),
            )
          } else {
            const honorifics = new Set(['mr.', 'mrs.', 'ms.', 'dr.', 'prof.'])
            const nameParts = teacherName.split(' ').filter((w) => !honorifics.has(w.toLowerCase()))
            const initials = nameParts
              .slice(0, 2)
              .map((w) => w[0]?.toUpperCase() ?? '')
              .join('')
            setComments((prev) => [
              {
                id: `tc-${Date.now()}`,
                teacherName,
                role,
                comment,
                initials: initials || 'T',
                avatarColor: 'bg-blue-100 text-blue-700',
                date: new Date().toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }),
                time: new Date().toLocaleTimeString('en-GB', { hour: 'numeric', minute: '2-digit' }),
                isLatest: true,
              },
              ...prev.map((c) => ({ ...c, isLatest: false })),
            ])
          }
          setCommentPanel(null)
        }}
      />

      <ViewCommentPanel comment={viewComment} onClose={() => setViewComment(null)} />

      <DeleteCommentModal
        comment={deleteComment}
        onClose={() => setDeleteComment(null)}
        onDelete={() => {
          setComments((prev) => prev.filter((c) => c.id !== deleteComment?.id))
          setDeleteComment(null)
        }}
      />

      <ViewObservationPanel observation={viewObservation} onClose={() => setViewObservation(null)} />

      <DuplicateObservationPanel
        observation={duplicateObservation}
        onClose={() => setDuplicateObservation(null)}
        onDuplicate={({ title, description, status }) => {
          if (duplicateObservation) {
            setObservations((prev) => [
              ...prev,
              {
                ...duplicateObservation,
                id: `obs-${Date.now()}`,
                title,
                description,
                status,
                type: status === 'Positive' ? 'positive' : status === 'Needs Attention' ? 'needs-attention' : 'neutral',
                date: new Date().toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }),
                time: new Date().toLocaleTimeString('en-GB', { hour: 'numeric', minute: '2-digit' }),
              },
            ])
          }
          setDuplicateObservation(null)
        }}
      />

      <DeleteObservationModal
        observation={deleteObservation}
        onClose={() => setDeleteObservation(null)}
        onDelete={() => {
          setObservations((prev) => prev.filter((o) => o.id !== deleteObservation?.id))
          setDeleteObservation(null)
        }}
      />

      <UploadEducationDocumentModal
        open={uploadDocumentOpen}
        onClose={() => setUploadDocumentOpen(false)}
        onUpload={({ file, name, category }) => {
          setDocuments((prev) => [
            {
              id: `ed-${Date.now()}`,
              name,
              category,
              uploadedBy: 'Grace Wanjiku',
              date: new Date().toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }),
              size: `${Math.max(1, Math.round(file.size / 1024))} KB`,
            },
            ...prev,
          ])
          setUploadDocumentOpen(false)
        }}
      />

      <ViewEducationDocumentPanel document={viewDocument} onClose={() => setViewDocument(null)} />

      <DeleteEducationDocumentModal
        document={deleteDocument}
        onClose={() => setDeleteDocument(null)}
        onDelete={() => {
          setDocuments((prev) => prev.filter((d) => d.id !== deleteDocument?.id))
          setDeleteDocument(null)
        }}
      />

      <DeleteRecordModal
        record={deleteRecord ? record : null}
        beneficiaryName={beneficiary.name}
        onClose={() => setDeleteRecord(false)}
        onDelete={() => {
          setDeleteRecord(false)
          navigate('/?tab=education')
        }}
      />
    </div>
  )
}
