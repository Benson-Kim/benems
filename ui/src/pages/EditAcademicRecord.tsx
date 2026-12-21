import { useState } from 'react'
import { ArrowLeft } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'
import { BeneficiaryHeader } from '@/components/beneficiary/BeneficiaryHeader'
import { DateField } from '@/components/ui/DateField'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { beneficiary } from '@/lib/familyData'
import { academicRecords } from '@/lib/educationData'
import { inputClass, labelClass } from '@/lib/formStyles'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { formatCount, formatDecimal, maskWith } from '@/lib/masks'
import { isoOfDisplay, localTodayIso } from '@/lib/dates'
import { Select } from '@/components/ui/Select'

const years = ['2023', '2024', '2025', '2026']
const levels = ['Form 1', 'Form 2', 'Form 3', 'Form 4']
const terms = ['Term 1', 'Term 2', 'Term 3']
const grades = ['A (80-100)', 'B (70-79)', 'C (60-69)', 'D (50-59)', 'E (40-49)', 'F (Below 40)']

export function EditAcademicRecord() {
  const { recordId } = useParams()
  return <EditAcademicRecordForm key={recordId} recordId={recordId} />
}

function EditAcademicRecordForm({ recordId }: { recordId?: string }) {
  const navigate = useNavigate()
  const record = academicRecords.find((r) => r.id === recordId) ?? academicRecords[0]

  const [notes, setNotes] = useState(record.notes ?? '')

  const backTo = () => navigate(-1)

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <Button
        onClick={backTo} variant="link"
      >
        <ArrowLeft className="size-4" /> Back to Academic History
      </Button>

      <div>
        <h1 className="text-2xl font-bold text-ink">Edit Academic Record</h1>
        <p className="text-sm text-ink-soft">Update the academic performance details for this term/record.</p>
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
          <h2 className="text-base font-semibold text-ink">Academic Record Details</h2>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label className={labelClass}>
                Academic Year <span className="text-brand-red">*</span>
              </label>
              <Select defaultValue={record.academicYear}>
                {years.map((y) => (
                  <option key={y} value={y}>{y}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Level (Form) <span className="text-brand-red">*</span>
              </label>
              <Select defaultValue={record.level}>
                {levels.map((l) => (
                  <option key={l} value={l}>{l}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Term <span className="text-brand-red">*</span>
              </label>
              <Select defaultValue={record.term}>
                {terms.map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </Select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label className={labelClass}>
                Record Date <span className="text-brand-red">*</span>
              </label>
              <DateField defaultValue={isoOfDisplay(record.recordDate)} max={localTodayIso()} />
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Recorded By <span className="text-brand-red">*</span>
              </label>
              <Select defaultValue={record.recordedBy}>
                <option value={record.recordedBy}>{record.recordedBy}</option>
                <option value="Peter Ndungu">Peter Ndungu</option>
                <option value="Mary Kamau">Mary Kamau</option>
              </Select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Subjects Recorded <span className="text-brand-red">*</span>
              </label>
              <input inputMode="numeric" defaultValue={record.subjectsRecorded} onChange={maskWith(formatCount)} className={inputClass} />
            </div>
          </div>

          <h3 className="border-t border-line pt-5 text-base font-semibold text-ink">Performance Summary</h3>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
            <div className="space-y-1.5">
              <label className={labelClass}>
                Average Grade <span className="text-brand-red">*</span>
              </label>
              <Select defaultValue={record.averageGrade}>
                <option value={record.averageGrade}>{record.averageGrade}</option>
                {grades.map((g) => (
                  <option key={g} value={g}>{g}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Grade Points <span className="text-brand-red">*</span>
              </label>
              <input inputMode="decimal" defaultValue={record.gradePoints} onChange={maskWith((v) => formatDecimal(v, 1))} className={inputClass} />
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Position <span className="text-brand-red">*</span>
              </label>
              <input inputMode="numeric" defaultValue={record.position} onChange={maskWith(formatCount)} className={inputClass} />
            </div>
            <div className="space-y-1.5">
              <label className={labelClass}>
                Total in Class <span className="text-brand-red">*</span>
              </label>
              <input inputMode="numeric" defaultValue={record.totalInClass} onChange={maskWith(formatCount)} className={inputClass} />
            </div>
          </div>

          <h3 className="border-t border-line pt-5 text-base font-semibold text-ink">Notes (Optional)</h3>

          <div className="space-y-1.5">
            <label className={labelClass}>Notes or remarks about this record</label>
            <TextArea
                value={notes}
                maxLength={500}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Add any notes or remarks about this academic record..."
                rows={3}
              />
          </div>

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <Button variant="secondary" onClick={backTo}>Cancel</Button>
            <Button variant="primary" onClick={backTo}>Save Changes</Button>
          </div>
        </div>

        <div className="space-y-6">
          <div className="rounded-xl border border-line bg-surface p-5">
            <h2 className="mb-4 text-base font-semibold text-ink">Record Summary</h2>
            <div className="rounded-lg border border-line p-4">
              <div className="flex items-center justify-between">
                <p className="text-sm font-semibold text-ink">
                  {record.level} &middot; {record.term} &middot; {record.academicYear}
                </p>
                {record.isCurrent && (
                  <span className="rounded-full bg-success/10 px-2.5 py-0.5 text-xs font-medium text-success">
                    Current Record
                  </span>
                )}
              </div>
              <dl className="mt-3 space-y-2.5 text-sm">
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Average Grade</dt>
                  <dd className="font-medium text-ink">{record.averageGrade}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Grade Points</dt>
                  <dd className="font-medium text-ink">{record.gradePoints.toFixed(1)}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Position</dt>
                  <dd className="font-medium text-ink">{record.position} of {record.totalInClass}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Subjects Recorded</dt>
                  <dd className="font-medium text-ink">{record.subjectsRecorded}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Record Date</dt>
                  <dd className="font-medium text-ink">{record.recordDate}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Recorded By</dt>
                  <dd className="font-medium text-ink">{record.recordedBy}</dd>
                </div>
              </dl>
            </div>
          </div>

          <InfoPanel title="About Editing Records">
            <p>Ensure all information is accurate before saving changes. Updates will be reflected in performance history.</p>
          </InfoPanel>
        </div>
      </div>
    </div>
  )
}
