import { useSubmitLock } from '@/lib/useSubmitLock'
import { canReadBeneficiaryVia } from '@/lib/authContext'
import { BeneficiaryNotFound } from '@/components/beneficiary/BeneficiaryNotFound'
import { useId, useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, UploadCloud } from 'lucide-react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { readStateString } from '@/lib/routeState'
import { BeneficiaryRecordHeader } from '@/components/beneficiary/BeneficiaryRecordHeader'
import { AcademicRecordSummaryCard } from '@/components/beneficiary/AcademicRecordSummaryCard'
import { AttachmentsDropzone } from '@/components/family/AttachmentsDropzone'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { isBeneficiaryArchived, useBeneficiaryHeader, useIsBeneficiaryArchived } from '@/lib/beneficiaryProfileStore'
import { addEducationDocument, findAcademicRecord, makeEducationId, useEducationStoreVersion } from '@/lib/educationStore'
import { useSignedInUser } from '@/lib/session'
import { inputClass, labelClass } from '@/lib/formStyles'
import { Button } from '@/components/ui/Button'
import { formatDate, localTodayIso } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { TextArea } from '@/components/ui/TextArea'

export function UploadReportCard() {
  useEducationStoreVersion()
  const navigate = useNavigate()
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const { recordId: rawRecordId } = useParams()
  const recordId = rawRecordId?.trim() || undefined
  const requestedBeneficiaryId = searchParams.get('beneficiary')?.trim() || readStateString(location.state, 'beneficiaryId')
  const found = findAcademicRecord(recordId, requestedBeneficiaryId)
  const archived = useIsBeneficiaryArchived(found?.beneficiaryId)

  if (!found) {
    const fallbackHref = requestedBeneficiaryId
      ? `/beneficiaries/${encodeURIComponent(requestedBeneficiaryId)}?tab=education`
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
          Restore this beneficiary before uploading report cards.
        </p>
      </div>
    )
  }

  return (
    <UploadReportCardForm
      key={`${found.beneficiaryId}:${found.record.id}`}
      record={found.record}
      resolvedBeneficiaryId={found.beneficiaryId}
    />
  )
}

function UploadReportCardForm({
  record,
  resolvedBeneficiaryId,
}: {
  record: import('@/lib/educationTypes').AcademicRecord
  resolvedBeneficiaryId: string
}) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const fieldId = useId()
  const beneficiaryQuery = `?beneficiary=${encodeURIComponent(resolvedBeneficiaryId)}`
  const headerBeneficiary = useBeneficiaryHeader(resolvedBeneficiaryId)

  const [file, setFile] = useState<File | null>(null)
  const [documentTitle, setDocumentTitle] = useState('')
  const [description, setDescription] = useState('')
  const [error, setError] = useState<string | null>(null)

  const backTo = () =>
    navigate(`/education/${encodeURIComponent(record.id)}${beneficiaryQuery}`, {
      state: { beneficiaryId: resolvedBeneficiaryId },
    })

  const submitLock = useSubmitLock()
  const handleUpload = (e?: FormEvent) => {
    e?.preventDefault()
    if (!file || isBeneficiaryArchived(resolvedBeneficiaryId)) return
    setError(null)
    if (!submitLock.claim()) return
    try {
      addEducationDocument(
        record.id,
        {
          id: makeEducationId('rc'),
          name: documentTitle.trim() || file.name,
          category: 'Report Card',
          uploadedBy: user.name,
          date: formatDate(localTodayIso()),
          size: `${Math.max(1, Math.round(file.size / 1024))} KB`,
          description: description.trim() || undefined,
        },
        resolvedBeneficiaryId,
      )
      void queryClient.invalidateQueries({ queryKey: ['beneficiary', resolvedBeneficiaryId] })
      void queryClient.invalidateQueries({ queryKey: ['education-progress'] })
      void queryClient.invalidateQueries({ queryKey: ['education-summary'] })
      void queryClient.invalidateQueries({ queryKey: ['academic-progress'] })
      void queryClient.invalidateQueries({ queryKey: ['progress-summary'] })
      void queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] })
      void navigate(`/education/${encodeURIComponent(record.id)}${beneficiaryQuery}&subtab=documents`, {
        replace: true,
        state: { tab: 'documents', beneficiaryId: resolvedBeneficiaryId },
      })
    } catch (err) {
      submitLock.release()
      setError(err instanceof UserFacingError ? err.message : 'This report card could not be uploaded.')
    }
  }

  // A record outside the reader's schools reads as missing, whichever section they came through
  if (!canReadBeneficiaryVia(['Education', 'Beneficiaries'], resolvedBeneficiaryId ?? '')) return <BeneficiaryNotFound id={resolvedBeneficiaryId} />

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <Button onClick={backTo} variant="link">
        <ArrowLeft className="size-4" /> Back to Academic Record Details
      </Button>

      <div>
        <h1 className="text-2xl font-bold text-ink">Upload Report Card</h1>
        <p className="text-sm text-ink-soft">Upload the report card for this academic record.</p>
      </div>

      <BeneficiaryRecordHeader beneficiaryId={resolvedBeneficiaryId} header={headerBeneficiary} />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          <div className="grid grid-cols-2 gap-4 rounded-xl border border-line bg-surface-muted/60 p-4 sm:grid-cols-5">
            <div>
              <p className="text-xs text-ink-soft">Academic Year</p>
              <p className="text-sm font-semibold text-ink">{record.academicYear}</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Level (Form)</p>
              <p className="text-sm font-semibold text-ink">{record.level}</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Term</p>
              <p className="text-sm font-semibold text-ink">{record.term}</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Record Date</p>
              <p className="text-sm font-semibold text-ink">{record.recordDate}</p>
            </div>
            <div>
              <p className="text-xs text-ink-soft">Average Grade</p>
              <p className="text-sm font-semibold text-ink">{record.averageGrade}</p>
            </div>
          </div>

          <form noValidate onSubmit={handleUpload} className="space-y-5 rounded-xl border border-line bg-surface p-4">
            <h2 className="text-sm font-semibold text-ink">Upload Report Card File</h2>

            <div className="space-y-1.5">
              <span className={labelClass}>
                File <span className="text-brand-red">*</span>
              </span>
              <AttachmentsDropzone file={file} onFileSelect={setFile} />
            </div>

            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-title`} className={labelClass}>Document Title (Optional)</label>
              <input
                id={`${fieldId}-title`}
                value={documentTitle}
                onChange={(e) => setDocumentTitle(e.target.value)}
                placeholder="E.g. Form 2 Term 1 Report Card 2025"
                className={inputClass}
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-desc`} className={labelClass}>Description (Optional)</label>
              <TextArea
                id={`${fieldId}-desc`}
                value={description}
                maxLength={255}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Add any additional information about this report card..."
                rows={3}
              />
            </div>

            {error && (
              <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
                {error}
              </p>
            )}

            <div className="flex justify-end gap-3 border-t border-line pt-5">
              <Button type="button" variant="secondary" onClick={backTo}>Cancel</Button>
              <Button type="submit" variant="primary" disabled={!file}>
                <span className="flex items-center gap-2">
                  <UploadCloud className="size-4" /> Upload Document
                </span>
              </Button>
            </div>
          </form>
        </div>

        <div className="space-y-6">
          <AcademicRecordSummaryCard record={record} />
          <InfoPanel title="About Report Cards">
            <p>Upload the official report card for this term. This document will be stored securely and can be viewed by authorized users.</p>
            <p>Ensure the file is clear and all pages are included.</p>
          </InfoPanel>
        </div>
      </div>
    </div>
  )
}
