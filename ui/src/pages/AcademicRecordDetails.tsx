import { BeneficiaryNotFound } from '@/components/beneficiary/BeneficiaryNotFound'
import { canReadBeneficiaryVia } from '@/lib/authContext'
import { useId, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Pencil, MoreVertical, UploadCloud, FileEdit, Trash2, ChevronDown } from 'lucide-react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { readStateString } from '@/lib/routeState'
import { BeneficiaryRecordHeader } from '@/components/beneficiary/BeneficiaryRecordHeader'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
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
import { beneficiaryContext, keepsProfileExtras, useBeneficiaryHeader, useIsBeneficiaryArchived } from '@/lib/beneficiaryProfileStore'
import { subjects as seedSubjects } from '@/lib/educationData'
import { gradePointsText, positionText, type AcademicRecord, type Subject } from '@/lib/educationTypes'
import { ReasonModal } from '@/components/ui/RecordActions'
import { isServerApiMode } from '@/lib/apiMode'
import { educationHref, fetchRecordHistory, removeAcademicRecord, removeObservation, saveObservation } from '@/features/education/educationRecords'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { mayArchiveEntry } from '@/features/beneficiaries/entryAccess'
import {
  addEducationDocument,
  deleteEducationDocument as removeEducationDocument,
  deleteTeacherComment as removeTeacherComment,
  findAcademicRecord,
  listEducationDocuments,
  listObservations,
  listTeacherComments,
  makeEducationId,
  SEEDED_EDUCATION_BENEFICIARY_ID,
  upsertTeacherComment,
  useEducationStoreVersion,
} from '@/lib/educationStore'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import type { EducationDocument, HistoryEntry, Observation, TeacherComment } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { formatDate, localTodayIso } from '@/lib/dates'
import { UserFacingError, errorText } from '@/lib/errors'

const emptySubjects: Subject[] = []
const emptyHistory: HistoryEntry[] = []

// Subjects, teacher comments and documents have no place on the server, so an empty tab would read as "none recorded"
const subTabs = [
  { value: 'subjects', label: 'Subjects & Grades' },
  { value: 'comments', label: 'Teacher Comments' },
  { value: 'observations', label: 'Observations' },
  { value: 'history', label: 'History' },
  { value: 'documents', label: 'Documents' },
].filter((t) => keepsProfileExtras || t.value === 'observations' || t.value === 'history')
const firstTab = subTabs[0].value

export function AcademicRecordDetails() {
  useEducationStoreVersion()
  const { recordId: rawRecordId } = useParams()
  const recordId = rawRecordId?.trim() || undefined
  const [searchParams] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const stateTab = readStateString(location.state, 'tab')
  const requestedBeneficiaryId = searchParams.get('beneficiary')?.trim() || readStateString(location.state, 'beneficiaryId')
  const found = findAcademicRecord(recordId, requestedBeneficiaryId)

  if (!found) {
    const fallbackHref = requestedBeneficiaryId
      ? educationHref(requestedBeneficiaryId)
      : '/education'
    return (
      <div className="mx-auto max-w-3xl space-y-4 rounded-xl border border-line bg-surface p-6">
        <Button onClick={() => navigate(fallbackHref)} variant="link">
          <ArrowLeft className="size-4" /> Back to Education
        </Button>
        <h1 className="text-xl font-bold text-ink">Academic record not found</h1>
        <p className="text-sm text-ink-soft">
          This academic record may have been corrected or removed since, or belongs to a different beneficiary. Open the latest one from the
          education tab.
        </p>
      </div>
    )
  }

  return (
    <AcademicRecordDetailsContent
      key={`${found.beneficiaryId}:${found.record.id}`}
      record={found.record}
      resolvedBeneficiaryId={found.beneficiaryId}
      stateTab={stateTab}
    />
  )
}

function AcademicRecordDetailsContent({
  record,
  resolvedBeneficiaryId,
  stateTab,
}: {
  record: AcademicRecord
  resolvedBeneficiaryId: string
  stateTab: string | undefined
}) {
  const tabsId = useId()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const isArchived = useIsBeneficiaryArchived(resolvedBeneficiaryId)
  const scope = beneficiaryContext(resolvedBeneficiaryId)
  const canEdit = !isArchived && can(user, 'beneficiary.edit', scope)
  const canRecord = !isArchived && can(user, 'education.record', scope)
  const beneficiaryQuery = `?beneficiary=${encodeURIComponent(resolvedBeneficiaryId)}`
  const headerBeneficiary = useBeneficiaryHeader(resolvedBeneficiaryId)
  const recordSubjects =
    resolvedBeneficiaryId === SEEDED_EDUCATION_BENEFICIARY_ID && record.id.startsWith('ar-') && record.subjectsRecorded > 0
      ? seedSubjects
      : emptySubjects

  const [searchParams, setSearchParams] = useSearchParams()
  const requestedSubTab = searchParams.get('subtab')?.trim() || stateTab || firstTab
  const subTab = subTabs.some((t) => t.value === requestedSubTab) ? requestedSubTab : firstTab
  const setSubTab = (next: string) => {
    if (!subTabs.some((t) => t.value === next)) return
    const params = new URLSearchParams(searchParams)
    if (!params.get('beneficiary')?.trim() && resolvedBeneficiaryId) params.set('beneficiary', resolvedBeneficiaryId)
    if (next === firstTab) params.delete('subtab')
    else params.set('subtab', next)
    if (params.toString() === searchParams.toString() && !stateTab) return
    setSearchParams(params, { replace: true })
  }

  const [comments, setComments] = useState<TeacherComment[]>(() =>
    listTeacherComments(record.id, resolvedBeneficiaryId),
  )
  const observations = listObservations(record.id, resolvedBeneficiaryId)
  const { sendOnce } = useKeyedIdempotency()
  const [saving, setSaving] = useState(false)
  const [documents, setDocuments] = useState<EducationDocument[]>(() =>
    listEducationDocuments(record.id, resolvedBeneficiaryId),
  )
  const { data: history = emptyHistory, isError: historyFailed, error: historyError } = useQuery({
    queryKey: ['beneficiary', resolvedBeneficiaryId, 'record-history', record.id],
    queryFn: ({ signal }) => fetchRecordHistory(resolvedBeneficiaryId, record.id, signal),
    enabled: subTab === 'history',
  })
  const [actionError, setActionError] = useState<string | null>(null)
  const invalidateEducationQueries = () => {
    void queryClient.invalidateQueries({ queryKey: ['beneficiary', resolvedBeneficiaryId] })
    void queryClient.invalidateQueries({ queryKey: ['education-progress'] })
    void queryClient.invalidateQueries({ queryKey: ['education-summary'] })
    void queryClient.invalidateQueries({ queryKey: ['academic-progress'] })
    void queryClient.invalidateQueries({ queryKey: ['progress-summary'] })
    void queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] })
  }

  const runEducationMutation = async (fn: () => unknown): Promise<boolean> => {
    if (saving) return false
    setSaving(true)
    try {
      await fn()
      setActionError(null)
      invalidateEducationQueries()
      return true
    } catch (err) {
      setActionError(err instanceof UserFacingError ? err.message : 'Unable to save that education change.')
      return false
    } finally {
      setSaving(false)
    }
  }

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

  const backHref = resolvedBeneficiaryId
    ? educationHref(resolvedBeneficiaryId)
    : '/beneficiaries'
  const backToHistory = () => navigate(backHref)
  const removeRecord = async (reason: string): Promise<boolean> => {
    if (!canEdit) return false
    const removed = await runEducationMutation(() =>
      sendOnce(['withdraw', record.id, record.version, reason], (key) => removeAcademicRecord(resolvedBeneficiaryId, record, reason, key)),
    )
    if (removed) void navigate(backHref, { replace: true })
    return removed
  }
  const forwardState = { beneficiaryId: resolvedBeneficiaryId }

  // A record outside the reader's schools reads as missing, whichever section they came through
  if (!canReadBeneficiaryVia(['Education', 'Beneficiaries'], resolvedBeneficiaryId ?? '')) return <BeneficiaryNotFound id={resolvedBeneficiaryId} />

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <Button onClick={backToHistory} variant="link">
        <ArrowLeft className="size-4" /> Back to Academic History
      </Button>

      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">Academic Record Details</h1>
          <p className="text-sm text-ink-soft">Detailed academic performance for this term/record.</p>
        </div>
        {(canEdit || canRecord) && (
          <div className="flex items-center gap-2.5">
            {canEdit && (
              <Button onClick={() => navigate(`/education/${encodeURIComponent(record.id)}/edit${beneficiaryQuery}`, { state: forwardState })}>
                <Pencil className="size-4" /> Edit Record
              </Button>
            )}
            <Menu
              aria-label="Academic record actions"
              trigger={
                <Button>
                  <MoreVertical className="size-4" aria-hidden="true" /> Actions <ChevronDown className="size-3.5" aria-hidden="true" />
                </Button>
              }
              items={[
                ...(canRecord
                  ? [
                      ...(keepsProfileExtras ? [{ label: 'Upload Report Card', icon: UploadCloud, onClick: () => navigate(`/education/${encodeURIComponent(record.id)}/upload-report-card${beneficiaryQuery}`, { state: forwardState }) }] : []),
                      { label: 'Add Observation', icon: FileEdit, onClick: () => navigate(`/education/${encodeURIComponent(record.id)}/observations/new${beneficiaryQuery}`, { state: forwardState }) },
                    ]
                  : []),
                ...(canEdit
                  ? [{ label: isServerApiMode ? 'Withdraw Record' : 'Delete Record', icon: Trash2, onClick: () => setDeleteRecord(true), variant: 'danger' as const, divider: canRecord }]
                  : []),
              ]}
            />
          </div>
        )}
      </div>

      <BeneficiaryRecordHeader beneficiaryId={resolvedBeneficiaryId} header={headerBeneficiary} />

      {isArchived && (
        <div role="status" className="rounded-lg border border-warning/30 bg-warning/10 px-4 py-3 text-sm text-ink">
          This beneficiary record is archived. Academic records are read-only until the beneficiary is restored.
        </div>
      )}

      <div className="space-y-5">
        <div className="rounded-xl border border-line bg-surface p-4">
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <p className="text-sm font-semibold text-ink">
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
              <p className="text-base font-bold tabular-nums text-ink">{record.averageGrade}</p>
              <p className="text-xs text-ink-soft">{record.gradeLabel}</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Grade Points</p>
              <p className="text-base font-bold tabular-nums text-ink">{gradePointsText(record)}{record.gradePoints == null ? '' : ` / ${record.subjectsRecorded}`}</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Position</p>
              <p className="text-base font-bold tabular-nums text-ink">{positionText(record)}</p>
              <p className="text-xs text-ink-soft">In Class</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Subjects Recorded</p>
              <p className="text-base font-bold tabular-nums text-ink">{record.subjectsRecorded}</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Record Date</p>
              <p className="text-base font-bold tabular-nums text-ink">{record.recordDate}</p>
              <p className="text-xs text-ink-soft">Recorded by {record.recordedBy}</p>
            </div>
          </div>
        </div>

        {actionError && (
          <div role="alert" className="rounded-lg border border-danger/30 bg-danger/10 px-4 py-2.5 text-sm text-danger">
            {actionError}
          </div>
        )}

        <Tabs id={tabsId} aria-label="Academic record sections" items={subTabs} value={subTab} onChange={setSubTab} />

        <TabPanel id={tabsId} items={subTabs} value={subTab}>
          {subTab === 'subjects' && <SubjectsGradesTab subjects={recordSubjects} />}

          {subTab === 'comments' && (
            <TeacherCommentsTab
              comments={comments}
              onAddComment={canRecord ? () => setCommentPanel({ mode: 'add', comment: null }) : undefined}
              onViewDetails={(c) => setViewComment(c)}
              onEdit={canRecord ? (c) => setCommentPanel({ mode: 'edit', comment: c }) : undefined}
              onCopy={(c) => (navigator.clipboard ? navigator.clipboard.writeText(c.comment) : Promise.reject(new Error('Clipboard unavailable')))}
              onDelete={canRecord ? (c) => setDeleteComment(c) : undefined}
            />
          )}

          {subTab === 'observations' && (
            <ObservationsTab
              observations={observations}
              onAddObservation={canRecord ? () => navigate(`/education/${encodeURIComponent(record.id)}/observations/new${beneficiaryQuery}`, { state: forwardState }) : undefined}
              onViewDetails={(o) => setViewObservation(o)}
              onEdit={canRecord && keepsProfileExtras ? (o) => navigate(`/education/${encodeURIComponent(record.id)}/observations/new${beneficiaryQuery}&observation=${encodeURIComponent(o.id)}`, { state: { observation: o, beneficiaryId: resolvedBeneficiaryId } }) : undefined}
              onDuplicate={canRecord ? (o) => setDuplicateObservation(o) : undefined}
              onDelete={canRecord ? (o) => setDeleteObservation(o) : undefined}
              canDelete={(o) => mayArchiveEntry(user, o)}
            />
          )}

          {subTab === 'history' &&
            (historyFailed ? (
              <p role="alert" className="text-sm text-danger">{errorText(historyError, 'The history could not be loaded. Open this tab again shortly.')}</p>
            ) : (
              <HistoryTab entries={history} />
            ))}

          {subTab === 'documents' && (
            <DocumentsTab
              documents={documents}
              onUpload={canRecord ? () => setUploadDocumentOpen(true) : undefined}
              onView={(d) => setViewDocument(d)}
              onDelete={canRecord ? (d) => setDeleteDocument(d) : undefined}
            />
          )}
        </TabPanel>
      </div>

      <TeacherCommentPanel
        open={!!commentPanel}
        editing={commentPanel?.comment ?? null}
        onClose={() => setCommentPanel(null)}
        onSave={({ teacherName, role, comment }) => {
          if (!canRecord) {
            setCommentPanel(null)
            return
          }
          const editingComment = commentPanel?.mode === 'edit' ? commentPanel.comment : null
          void runEducationMutation(() => {
            if (editingComment) {
              setComments(
                upsertTeacherComment(
                  record.id,
                  {
                    ...editingComment,
                    teacherName,
                    role,
                    comment,
                  },
                  resolvedBeneficiaryId,
                ),
              )
            } else {
              const honorifics = new Set(['mr.', 'mrs.', 'ms.', 'dr.', 'prof.'])
              const nameParts = teacherName.split(' ').filter((w) => !honorifics.has(w.toLowerCase()))
              const initials = nameParts
                .slice(0, 2)
                .map((w) => w[0]?.toUpperCase() ?? '')
                .join('')
              const next = upsertTeacherComment(
                record.id,
                {
                  id: makeEducationId('tc'),
                  teacherName,
                  role,
                  comment,
                  initials: initials || 'T',
                  avatarColor: 'bg-blue-100 text-blue-700',
                  date: formatDate(localTodayIso()),
                  time: new Date().toLocaleTimeString('en-GB', { hour: 'numeric', minute: '2-digit' }),
                  isLatest: true,
                },
                resolvedBeneficiaryId,
              )
              setComments(next)
            }
          })
          setCommentPanel(null)
        }}
      />

      <ViewCommentPanel comment={viewComment} onClose={() => setViewComment(null)} />

      <DeleteCommentModal
        comment={deleteComment}
        onClose={() => setDeleteComment(null)}
        onDelete={() => {
          if (canRecord && deleteComment) {
            void runEducationMutation(() => {
              setComments(removeTeacherComment(record.id, deleteComment.id, resolvedBeneficiaryId))
            })
          }
          setDeleteComment(null)
        }}
      />

      <ViewObservationPanel observation={viewObservation} onClose={() => setViewObservation(null)} />

      <DuplicateObservationPanel
        observation={duplicateObservation}
        busy={saving}
        error={actionError}
        onClose={() => setDuplicateObservation(null)}
        onDuplicate={({ title, description, status, date }) => {
          if (canRecord && duplicateObservation) {
            const copy: Observation = {
              ...duplicateObservation,
              title,
              description,
              status,
              type: status === 'Positive' ? 'positive' : status === 'Needs Attention' ? 'needs-attention' : 'neutral',
              date,
            }
            const time = new Date().toLocaleTimeString('en-GB', { hour: 'numeric', minute: '2-digit' })
            void runEducationMutation(() =>
              sendOnce(['copy', copy], (key) =>
                saveObservation(resolvedBeneficiaryId, record.id, { ...copy, id: makeEducationId('obs'), time }, key),
              ),
            ).then((saved) => {
              if (saved) setDuplicateObservation(null)
            })
          } else setDuplicateObservation(null)
        }}
      />

      <ReasonModal
        record={isServerApiMode && deleteObservation ? { id: deleteObservation.id, name: deleteObservation.title, observation: deleteObservation } : null}
        onClose={() => setDeleteObservation(null)}
        onConfirm={({ observation }, reason) =>
          runEducationMutation(() =>
            sendOnce(['archive', observation.id, observation.version, reason], (key) =>
              removeObservation(resolvedBeneficiaryId, record.id, observation, reason, key),
            ),
          )
        }
        busy={saving}
        refusal={actionError}
        fieldId="archive-observation"
        title="Archive observation"
        confirmLabel="Archive"
        placeholder="Why the observation no longer applies"
        explain={({ name }) => `"${name}" leaves this list. Your reason is kept with it.`}
      />

      <DeleteObservationModal
        observation={isServerApiMode ? null : deleteObservation}
        onClose={() => setDeleteObservation(null)}
        onDelete={() => {
          if (canRecord && deleteObservation) {
            void runEducationMutation(() => removeObservation(resolvedBeneficiaryId, record.id, deleteObservation, ''))
          }
          setDeleteObservation(null)
        }}
      />

      <UploadEducationDocumentModal
        open={uploadDocumentOpen}
        onClose={() => setUploadDocumentOpen(false)}
        onUpload={({ file, name, category }) => {
          if (canRecord) {
            void runEducationMutation(() => {
              setDocuments(
                addEducationDocument(
                  record.id,
                  {
                    id: makeEducationId('ed'),
                    name,
                    category,
                    uploadedBy: user.name,
                    date: formatDate(localTodayIso()),
                    size: `${Math.max(1, Math.round(file.size / 1024))} KB`,
                  },
                  resolvedBeneficiaryId,
                ),
              )
            })
          }
          setUploadDocumentOpen(false)
        }}
      />

      <ViewEducationDocumentPanel document={viewDocument} onClose={() => setViewDocument(null)} />

      <DeleteEducationDocumentModal
        document={deleteDocument}
        onClose={() => setDeleteDocument(null)}
        onDelete={() => {
          if (canRecord && deleteDocument) {
            void runEducationMutation(() => {
              setDocuments(removeEducationDocument(record.id, deleteDocument.id, resolvedBeneficiaryId))
            })
          }
          setDeleteDocument(null)
        }}
      />

      <ReasonModal
        record={isServerApiMode && deleteRecord ? { id: record.id, name: record.term } : null}
        onClose={() => setDeleteRecord(false)}
        onConfirm={(_, reason) => removeRecord(reason)}
        busy={saving}
        refusal={actionError}
        fieldId="withdraw-record"
        title="Withdraw academic record"
        confirmLabel="Withdraw"
        placeholder="Why this record should not count"
        explain={() => `${record.term} ${record.academicYear} leaves the academic history. What was recorded and your reason are kept.`}
      />

      <DeleteRecordModal
        record={deleteRecord && !isServerApiMode ? record : null}
        beneficiaryName={headerBeneficiary?.name ?? resolvedBeneficiaryId}
        onClose={() => setDeleteRecord(false)}
        onDelete={() => {
          setDeleteRecord(false)
          void removeRecord('')
        }}
      />
    </div>
  )
}
