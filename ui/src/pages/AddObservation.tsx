import { useState } from 'react'
import { ArrowLeft, Info } from 'lucide-react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { BeneficiaryHeader } from '@/components/beneficiary/BeneficiaryHeader'
import { AcademicRecordSummaryCard } from '@/components/beneficiary/AcademicRecordSummaryCard'
import { AttachmentsDropzone } from '@/components/family/AttachmentsDropzone'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { ModalButton } from '@/components/ui/Modal'
import { DateField } from '@/components/ui/DateField'
import { beneficiary } from '@/lib/familyData'
import { academicRecords } from '@/lib/educationData'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { Observation } from '@/lib/educationTypes'

const observationTypes = ['Strength', 'Improvement Area', 'Behavior', 'Participation', 'Other']
const subjects = ['Mathematics', 'English', 'Kiswahili', 'Biology', 'Chemistry', 'Physics', 'History', 'Geography']
const statuses = ['Positive', 'Needs Attention', 'Neutral']
const visibilities = ['Visible to Teachers', 'Visible to Staff Only', 'Visible to Guardian']
const DESCRIPTION_LIMIT = 1000

export function AddObservation() {
  const location = useLocation()
  const editing = (location.state as { observation?: Observation } | null)?.observation ?? null
  return <AddObservationForm key={editing?.id ?? 'new'} editing={editing} />
}

function AddObservationForm({ editing }: { editing: Observation | null }) {
  const navigate = useNavigate()
  const { recordId } = useParams()
  const record = academicRecords.find((r) => r.id === recordId) ?? academicRecords[0]

  const [title, setTitle] = useState(editing?.title ?? '')
  const [description, setDescription] = useState(editing?.description ?? '')

  const backTo = () => navigate(`/education/${record.id}`, { state: { tab: 'observations' } })

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <button
        onClick={backTo}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-action hover:text-action-hover"
      >
        <ArrowLeft className="size-4" /> Back to Academic Record Details
      </button>

      <div>
        <h1 className="text-2xl font-bold text-ink">{editing ? 'Edit Observation' : 'Add Observation'}</h1>
        <p className="text-sm text-ink-soft">Record an observation about the student's learning and progress.</p>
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
        <div className="space-y-5 rounded-xl border border-line bg-surface p-5 lg:col-span-2">
          <h2 className="text-base font-semibold text-ink">Observation Details</h2>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label className={labelClass}>
                Observation Type <span className="text-brand-red">*</span>
              </label>
              <select defaultValue={editing?.observationType ?? ''} className={inputClass}>
                <option value="" disabled>Select observation type</option>
                {observationTypes.map((o) => (
                  <option key={o} value={o}>{o}</option>
                ))}
              </select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>Subject (Optional)</label>
              <select defaultValue={editing?.subject ?? ''} className={inputClass}>
                <option value="">Select subject (if relevant)</option>
                {subjects.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Status <span className="text-brand-red">*</span>
              </label>
              <select defaultValue={editing?.status ?? ''} className={inputClass}>
                <option value="" disabled>Select status</option>
                {statuses.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </select>
            </div>
          </div>

          <div className="space-y-1.5">
            <label className={labelClass}>
              Observation Title <span className="text-brand-red">*</span>
            </label>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="E.g. Consistent Improvement in Mathematics"
              className={inputClass}
            />
          </div>

          <div className="space-y-1.5">
            <label className={labelClass}>
              Observation Description <span className="text-brand-red">*</span>
            </label>
            <div className="relative">
              <textarea
                value={description}
                maxLength={DESCRIPTION_LIMIT}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Describe the observation in detail..."
                rows={4}
                className={`${inputClass} resize-none pb-6`}
              />
              <span className="pointer-events-none absolute bottom-2 right-3 text-xs text-ink-soft">
                {description.length}/{DESCRIPTION_LIMIT}
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label className={labelClass}>
                Date Observed <span className="text-brand-red">*</span>
              </label>
              <DateField value={editing?.date ?? record.recordDate} />
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Observed By <span className="text-brand-red">*</span>
              </label>
              <select defaultValue={editing?.author ?? ''} className={inputClass}>
                <option value="" disabled>Select staff</option>
                <option value="Grace Wanjiku">Grace Wanjiku</option>
                <option value="Mr. David Mwangi">Mr. David Mwangi</option>
                <option value="Mrs. Anne Kimani">Mrs. Anne Kimani</option>
              </select>
            </div>
            <div className="space-y-1.5">
              <label className={`${labelClass} flex items-center gap-1.5`}>
                Visibility <span className="text-brand-red">*</span>
                <Info className="size-3.5 text-ink-soft" />
              </label>
              <select defaultValue={editing?.visibility ?? 'Visible to Teachers'} className={inputClass}>
                {visibilities.map((v) => (
                  <option key={v} value={v}>{v}</option>
                ))}
              </select>
            </div>
          </div>

          <div className="space-y-1.5">
            <label className={labelClass}>Attachments (Optional)</label>
            <AttachmentsDropzone />
          </div>

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <ModalButton variant="secondary" onClick={backTo}>Cancel</ModalButton>
            <ModalButton variant="primary" disabled={!title.trim() || !description.trim()} onClick={backTo}>
              Save Observation
            </ModalButton>
          </div>
        </div>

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
