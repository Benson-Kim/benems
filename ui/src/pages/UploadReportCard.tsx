import { useState } from 'react'
import { ArrowLeft, UploadCloud } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'
import { BeneficiaryHeader } from '@/components/beneficiary/BeneficiaryHeader'
import { AcademicRecordSummaryCard } from '@/components/beneficiary/AcademicRecordSummaryCard'
import { AttachmentsDropzone } from '@/components/family/AttachmentsDropzone'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { ModalButton } from '@/components/ui/Modal'
import { beneficiary } from '@/lib/familyData'
import { academicRecords } from '@/lib/educationData'
import { inputClass, labelClass } from '@/lib/formStyles'

export function UploadReportCard() {
  const navigate = useNavigate()
  const { recordId } = useParams()
  const record = academicRecords.find((r) => r.id === recordId) ?? academicRecords[0]

  const [file, setFile] = useState<File | null>(null)
  const [documentTitle, setDocumentTitle] = useState('')
  const [description, setDescription] = useState('')

  const backTo = () => navigate(`/education/${record.id}`)

  const handleUpload = () => {
    if (!file) return
    navigate(`/education/${record.id}`, {
      state: {
        tab: 'documents',
        newDocument: {
          id: `rc-${Date.now()}`,
          name: documentTitle.trim() || file.name,
          category: 'Report Card' as const,
          uploadedBy: 'Grace Wanjiku',
          date: new Date().toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }),
          size: `${Math.max(1, Math.round(file.size / 1024))} KB`,
        },
      },
    })
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <button
        onClick={backTo}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-action hover:text-action-hover"
      >
        <ArrowLeft className="size-4" /> Back to Academic Record Details
      </button>

      <div>
        <h1 className="text-2xl font-bold text-ink">Upload Report Card</h1>
        <p className="text-sm text-ink-soft">Upload the report card for this academic record.</p>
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

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          <div className="grid grid-cols-2 gap-4 rounded-xl border border-line bg-surface-muted/60 p-5 sm:grid-cols-5">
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

          <div className="space-y-5 rounded-xl border border-line bg-surface p-5">
            <h2 className="text-base font-semibold text-ink">Upload Report Card File</h2>

            <div className="space-y-1.5">
              <label className={labelClass}>
                File <span className="text-brand-red">*</span>
              </label>
              <AttachmentsDropzone onFileSelect={setFile} />
            </div>

            <div className="space-y-1.5">
              <label className={labelClass}>Document Title (Optional)</label>
              <input
                value={documentTitle}
                onChange={(e) => setDocumentTitle(e.target.value)}
                placeholder="E.g. Form 2 Term 1 Report Card 2025"
                className={inputClass}
              />
            </div>

            <div className="space-y-1.5">
              <label className={labelClass}>Description (Optional)</label>
              <div className="relative">
                <textarea
                  value={description}
                  maxLength={255}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Add any additional information about this report card..."
                  rows={3}
                  className={`${inputClass} resize-none pb-6`}
                />
                <span className="pointer-events-none absolute bottom-2 right-3 text-xs text-ink-soft">
                  {description.length}/255
                </span>
              </div>
            </div>

            <div className="flex justify-end gap-3 border-t border-line pt-5">
              <ModalButton variant="secondary" onClick={backTo}>Cancel</ModalButton>
              <ModalButton variant="primary" disabled={!file} onClick={handleUpload}>
                <span className="flex items-center gap-2">
                  <UploadCloud className="size-4" /> Upload Document
                </span>
              </ModalButton>
            </div>
          </div>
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
