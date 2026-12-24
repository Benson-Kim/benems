import { useSubmitLock } from '@/lib/useSubmitLock'
import { BeneficiaryNotFound } from '@/components/beneficiary/BeneficiaryNotFound'
import { useId, useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Info } from 'lucide-react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { readStateRecord, readStateString } from '@/lib/routeState'
import { useOpenedRecord } from '@/features/education/useOpenedRecord'
import { BeneficiaryRecordHeader } from '@/components/beneficiary/BeneficiaryRecordHeader'
import { AcademicRecordSummaryCard } from '@/components/beneficiary/AcademicRecordSummaryCard'
import { AttachmentsDropzone } from '@/components/family/AttachmentsDropzone'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { DateField } from '@/components/ui/DateField'
import { isBeneficiaryArchived, useBeneficiaryHeader, useIsBeneficiaryArchived } from '@/lib/beneficiaryProfileStore'
import { isServerApiMode } from '@/lib/apiMode'
import { currentRecordId, educationHref, saveObservation } from '@/features/education/educationRecords'
import { listObservations, makeEducationId, useEducationStoreVersion } from '@/lib/educationStore'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { useTeamMembers } from '@/lib/teamMembers'
import { canAccessSection } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { Observation, ObservationStatus, ObservationType } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { formatDate, isoOfDisplay, localTodayIso } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { Select } from '@/components/ui/Select'

const observationTypes = ['Strength', 'Improvement Area', 'Behavior', 'Participation', 'Other']
const subjects = ['Mathematics', 'English', 'Kiswahili', 'Biology', 'Chemistry', 'Physics', 'History', 'Geography']
const statuses = ['Positive', 'Needs Attention', 'Neutral']
const visibilities = ['Visible to Teachers', 'Visible to Staff Only', 'Visible to Guardian']
const DESCRIPTION_LIMIT = 1000

export function AddObservation() {
  const recordId = useParams().recordId?.trim() || undefined
  return <ObservationEditor key={recordId ?? 'none'} recordId={recordId} />
}

function ObservationEditor({ recordId }: Readonly<{ recordId: string | undefined }>) {
  useEducationStoreVersion()
  const location = useLocation()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const stateObservation = readStateRecord<Observation>(location.state, 'observation')
  const requestedBeneficiaryId = searchParams.get('beneficiary')?.trim() || readStateString(location.state, 'beneficiaryId')
  const found = useOpenedRecord(recordId, requestedBeneficiaryId)
  const archived = useIsBeneficiaryArchived(found?.beneficiaryId)
  const requestedObservationId = searchParams.get('observation')?.trim() || stateObservation?.id.trim() || undefined
  // The server keeps observations as they were written, so there is nothing to edit there
  const editing = found && requestedObservationId && !isServerApiMode
    ? (listObservations(found.record.id, found.beneficiaryId).find((o) => o.id === requestedObservationId) ?? null)
    : null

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
        <p className="text-sm text-ink-soft">This academic record could not be found.</p>
      </div>
    )
  }

  if (archived) {
    const backHref = `/education/${encodeURIComponent(found.record.id)}?beneficiary=${encodeURIComponent(found.beneficiaryId)}`
    return (
      <div className="mx-auto max-w-3xl space-y-4 rounded-xl border border-line bg-surface p-6">
        <Button onClick={() => navigate(backHref, { state: { beneficiaryId: found.beneficiaryId } })} variant="link">
          <ArrowLeft className="size-4" /> Back to Academic Record Details
        </Button>
        <h1 className="text-xl font-bold text-ink">Archived beneficiary</h1>
        <p className="text-sm text-ink-soft">
          Restore this beneficiary before recording or editing observations.
        </p>
      </div>
    )
  }

  return (
    <AddObservationForm
      key={`${found.beneficiaryId}:${found.record.id}:${editing?.id ?? 'new'}`}
      editing={editing}
      record={found.record}
      resolvedBeneficiaryId={found.beneficiaryId}
    />
  )
}

function AddObservationForm({
  editing,
  record,
  resolvedBeneficiaryId,
}: {
  editing: Observation | null
  record: import('@/lib/educationTypes').AcademicRecord
  resolvedBeneficiaryId: string
}) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const members = useTeamMembers()
  const fieldId = useId()
  const headerBeneficiary = useBeneficiaryHeader(resolvedBeneficiaryId)

  const [title, setTitle] = useState(editing?.title ?? '')
  const [description, setDescription] = useState(editing?.description ?? '')
  const [observationType, setObservationType] = useState(editing?.observationType ?? observationTypes[0])
  const [subject, setSubject] = useState(editing?.subject ?? '')
  const [status, setStatus] = useState<ObservationStatus>((editing?.status as ObservationStatus) ?? 'Positive')
  const [observedDateIso, setObservedDateIso] = useState(
    () => isoOfDisplay(editing?.date ?? '') || localTodayIso(),
  )
  const [author, setAuthor] = useState(editing?.author ?? user.name)
  const [visibility, setVisibility] = useState(editing?.visibility ?? 'Visible to Teachers')
  const [attachment, setAttachment] = useState<File | null>(null)
  const [error, setError] = useState<string | null>(null)

  // The server always records the signed-in person as the author
  const staffOptions = isServerApiMode ? [user.name] : Array.from(
    new Set([editing?.author, user.name, ...members.filter((m) => !m.archivedAt).map((m) => m.name)].filter(Boolean)),
  )

  const typeOf = (s: ObservationStatus): ObservationType =>
    s === 'Positive' ? 'positive' : s === 'Needs Attention' ? 'needs-attention' : 'neutral'

  const navigateBack = (replace = false) => {
    void navigate(`/education/${encodeURIComponent(currentRecordId(resolvedBeneficiaryId, record))}?beneficiary=${encodeURIComponent(resolvedBeneficiaryId)}&subtab=observations`, {
      replace,
      state: { tab: 'observations', beneficiaryId: resolvedBeneficiaryId },
    })
  }
  const backTo = () => navigateBack(false)

  const submitLock = useSubmitLock()
  const { keyFor } = useKeyedIdempotency()
  const [observationId] = useState(() => editing?.id ?? makeEducationId('obs'))
  const [startedAt] = useState(() => new Date().toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }))
  const handleSave = async (e?: FormEvent) => {
    e?.preventDefault()
    if (isBeneficiaryArchived(resolvedBeneficiaryId)) return
    if (!title.trim() || !description.trim()) {
      setError('Enter both an observation title and description before saving.')
      return
    }
    if (!observedDateIso) {
      setError('Choose the date observed before saving.')
      return
    }
    if (observedDateIso > localTodayIso()) {
      setError('Date observed cannot be in the future.')
      return
    }
    if (!submitLock.claim()) return
    try {
      setError(null)
      const observation: Observation = {
        id: observationId,
        type: typeOf(status),
        status,
        title: title.trim(),
        description: description.trim(),
        author: author || user.name,
        date: formatDate(observedDateIso),
        time: editing?.time ?? startedAt,
        observationType,
        subject: subject || undefined,
        visibility,
        attachmentName: attachment?.name ?? editing?.attachmentName,
      }
      await saveObservation(resolvedBeneficiaryId, record.id, observation, keyFor(JSON.stringify(observation)))
    } catch (err) {
      submitLock.release()
      setError(err instanceof UserFacingError ? err.message : 'Unable to save this observation.')
      return
    }
    void queryClient.invalidateQueries({ queryKey: ['beneficiary', resolvedBeneficiaryId] })
    void queryClient.invalidateQueries({ queryKey: ['education-progress'] })
    void queryClient.invalidateQueries({ queryKey: ['education-summary'] })
    void queryClient.invalidateQueries({ queryKey: ['academic-progress'] })
    void queryClient.invalidateQueries({ queryKey: ['progress-summary'] })
    void queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] })
    navigateBack(true)
  }

  if (!headerBeneficiary && canAccessSection(user, 'Beneficiaries')) return <BeneficiaryNotFound id={resolvedBeneficiaryId} />

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <Button onClick={backTo} variant="link">
        <ArrowLeft className="size-4" /> Back to Academic Record Details
      </Button>

      <div>
        <h1 className="text-2xl font-bold text-ink">{editing ? 'Edit Observation' : 'Add Observation'}</h1>
        <p className="text-sm text-ink-soft">Record an observation about the student's learning and progress.</p>
      </div>

      <BeneficiaryRecordHeader beneficiaryId={resolvedBeneficiaryId} header={headerBeneficiary} />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <form noValidate onSubmit={(e) => void handleSave(e)} className="space-y-5 rounded-xl border border-line bg-surface p-4 lg:col-span-2">
          <h2 className="text-sm font-semibold text-ink">Observation Details</h2>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-type`} className={labelClass}>
                Observation Type <span className="text-brand-red">*</span>
              </label>
              <Select id={`${fieldId}-type`} value={observationType} onChange={(v) => setObservationType(v)}>
                <option value="" disabled>Select observation type</option>
                {observationTypes.map((o) => (
                  <option key={o} value={o}>{o}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-subject`} className={labelClass}>Subject (Optional)</label>
              <Select id={`${fieldId}-subject`} value={subject} onChange={(v) => setSubject(v)}>
                <option value="">Select subject (if relevant)</option>
                {subjects.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-status`} className={labelClass}>
                Status <span className="text-brand-red">*</span>
              </label>
              <Select id={`${fieldId}-status`} value={status} onChange={(v) => setStatus(v as ObservationStatus)}>
                <option value="" disabled>Select status</option>
                {statuses.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </Select>
            </div>
          </div>

          {error && (
            <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
              {error}
            </p>
          )}

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-title`} className={labelClass}>
              Observation Title <span className="text-brand-red">*</span>
            </label>
            <input
              id={`${fieldId}-title`}
              value={title}
              onChange={(e) => {
                setTitle(e.target.value)
                if (error) setError(null)
              }}
              placeholder="E.g. Consistent Improvement in Mathematics"
              className={inputClass}
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-desc`} className={labelClass}>
              Observation Description <span className="text-brand-red">*</span>
            </label>
            <TextArea
              id={`${fieldId}-desc`}
              value={description}
              maxLength={DESCRIPTION_LIMIT}
              onChange={(e) => {
                setDescription(e.target.value)
                if (error) setError(null)
              }}
              placeholder="Describe the observation in detail..."
              rows={4}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-date`} className={labelClass}>
                Date Observed <span className="text-brand-red">*</span>
              </label>
              <DateField
                id={`${fieldId}-date`}
                value={observedDateIso}
                onChange={(iso) => {
                  setObservedDateIso(iso)
                  if (error) setError(null)
                }}
                max={localTodayIso()}
              />
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-author`} className={labelClass}>
                Observed By <span className="text-brand-red">*</span>
              </label>
              <Select id={`${fieldId}-author`} value={author} onChange={(v) => setAuthor(v)}>
                <option value="" disabled>Select staff</option>
                {staffOptions.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-visibility`} className={`${labelClass} flex items-center gap-1.5`}>
                Visibility <span className="text-brand-red">*</span>
                <Info className="size-3.5 text-ink-soft" aria-hidden="true" />
              </label>
              <Select id={`${fieldId}-visibility`} value={visibility} onChange={(v) => setVisibility(v)}>
                {visibilities.map((v) => (
                  <option key={v} value={v}>{v}</option>
                ))}
              </Select>
            </div>
          </div>

          {!isServerApiMode && (
            <div className="space-y-1.5">
              <span className={labelClass}>Attachments (Optional)</span>
              <AttachmentsDropzone file={attachment} onFileSelect={setAttachment} />
            </div>
          )}

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <Button type="button" variant="secondary" onClick={backTo}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={submitLock.busy || !title.trim() || !description.trim()}>
              Save Observation
            </Button>
          </div>
        </form>

        <div className="space-y-6">
          <AcademicRecordSummaryCard record={record} />
          <InfoPanel title="About Observations">
            <p>Observations help track a student's progress, strengths, challenges and behavior over time.</p>
            <p>Use clear and specific notes to support learning and decision making.</p>
          </InfoPanel>
        </div>
      </div>
    </div>
  )
}
