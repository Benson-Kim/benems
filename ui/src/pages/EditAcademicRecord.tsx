import { useSubmitLock } from '@/lib/useSubmitLock'
import { canReadBeneficiaryVia } from '@/lib/authContext'
import { BeneficiaryNotFound } from '@/components/beneficiary/BeneficiaryNotFound'
import { useId, useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { readStateString } from '@/lib/routeState'
import { BeneficiaryRecordHeader } from '@/components/beneficiary/BeneficiaryRecordHeader'
import { DateField } from '@/components/ui/DateField'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { isBeneficiaryArchived, useBeneficiaryHeader, useIsBeneficiaryArchived } from '@/lib/beneficiaryProfileStore'
import { findAcademicRecord, updateAcademicRecord, useEducationStoreVersion } from '@/lib/educationStore'
import { useTeamMembers } from '@/lib/teamMembers'
import { useSignedInUser } from '@/lib/session'
import { inputClass, labelClass } from '@/lib/formStyles'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { formatCount, formatDecimal } from '@/lib/masks'
import { formatDate, isoOfDisplay, localTodayIso } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { Select } from '@/components/ui/Select'

const years = ['2023', '2024', '2025', '2026']
const levels = ['Form 1', 'Form 2', 'Form 3', 'Form 4']
const terms = ['Term 1', 'Term 2', 'Term 3']
const grades = ['A', 'A-', 'B+', 'B', 'B-', 'C+', 'C', 'C-', 'D+', 'D', 'D-', 'E']

function labelForGrade(grade: string): string {
  const g = grade.trim().toUpperCase()
  if (g.startsWith('A')) return 'Excellent'
  if (g.startsWith('B')) return 'Very Good'
  if (g.startsWith('C')) return 'Good'
  if (g.startsWith('D')) return 'Fair'
  if (g === '—' || g === '') return 'Pending'
  return 'Needs Support'
}

export function EditAcademicRecord() {
  useEducationStoreVersion()
  const { recordId: rawRecordId } = useParams()
  const recordId = rawRecordId?.trim() || undefined
  const [searchParams] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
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
          Restore this beneficiary before editing their academic records.
        </p>
      </div>
    )
  }

  return (
    <EditAcademicRecordForm
      key={`${found.beneficiaryId}:${found.record.id}`}
      record={found.record}
      resolvedBeneficiaryId={found.beneficiaryId}
    />
  )
}

function EditAcademicRecordForm({
  record,
  resolvedBeneficiaryId,
}: {
  record: import('@/lib/educationTypes').AcademicRecord
  resolvedBeneficiaryId: string
}) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const members = useTeamMembers()
  const fieldId = useId()
  const headerBeneficiary = useBeneficiaryHeader(resolvedBeneficiaryId)

  const [academicYear, setAcademicYear] = useState(record.academicYear)
  const [level, setLevel] = useState(record.level)
  const [term, setTerm] = useState(record.term)
  const [recordDateIso, setRecordDateIso] = useState(() => isoOfDisplay(record.recordDate))
  const [recordedBy, setRecordedBy] = useState(record.recordedBy)
  const [subjectsRecorded, setSubjectsRecorded] = useState(() => String(record.subjectsRecorded))
  const [averageGrade, setAverageGrade] = useState(record.averageGrade)
  const [gradePoints, setGradePoints] = useState(() => String(record.gradePoints))
  const [position, setPosition] = useState(() => String(record.position))
  const [totalInClass, setTotalInClass] = useState(() => String(record.totalInClass))
  const [notes, setNotes] = useState(record.notes ?? '')
  const [error, setError] = useState<string | null>(null)

  const staffOptions = Array.from(
    new Set([record.recordedBy, user.name, ...members.filter((m) => !m.archivedAt).map((m) => m.name)].filter(Boolean)),
  )

  const yearOptions = years.includes(record.academicYear) ? years : [record.academicYear, ...years]
  const levelOptions = levels.includes(record.level) ? levels : [record.level, ...levels]
  const gradeOptions = grades.includes(record.averageGrade) ? grades : [record.averageGrade, ...grades]

  const parseStrict = (raw: string): number | null => {
    const trimmed = raw.trim()
    if (!trimmed) return null
    const n = Number(trimmed)
    return Number.isFinite(n) ? n : null
  }

  const navigateBack = (replace = false) => {
    void navigate(`/education/${encodeURIComponent(record.id)}?beneficiary=${encodeURIComponent(resolvedBeneficiaryId)}`, {
      replace,
      state: { beneficiaryId: resolvedBeneficiaryId },
    })
  }
  const backTo = () => navigateBack(false)

  const submitLock = useSubmitLock()
  const handleSave = (e?: FormEvent) => {
    e?.preventDefault()
    if (isBeneficiaryArchived(resolvedBeneficiaryId)) {
      setError('This beneficiary is archived and academic records cannot be edited.')
      return
    }
    if (!recordDateIso) {
      setError('Choose a record date before saving.')
      return
    }
    const parsedSubjects = parseStrict(subjectsRecorded)
    const parsedPoints = parseStrict(gradePoints)
    const parsedPosition = parseStrict(position)
    const parsedTotal = parseStrict(totalInClass)
    if (parsedSubjects === null || !Number.isInteger(parsedSubjects) || parsedSubjects < 1 || parsedSubjects > 50) {
      setError('Subjects recorded must be a whole number between 1 and 50.')
      return
    }
    if (parsedPoints === null || parsedPoints < 0 || parsedPoints > 12) {
      setError('Grade points must be between 0 and 12.')
      return
    }
    if (parsedPosition === null || !Number.isInteger(parsedPosition) || parsedPosition < 1) {
      setError('Class position must be a whole number of at least 1.')
      return
    }
    if (parsedTotal === null || !Number.isInteger(parsedTotal) || parsedTotal < 1 || parsedTotal > 10000) {
      setError('Total in class must be a whole number between 1 and 10,000.')
      return
    }
    if (parsedPosition > parsedTotal) {
      setError('Class position cannot be greater than total in class.')
      return
    }
    if (!submitLock.claim()) return
    try {
      setError(null)
      updateAcademicRecord(
        record.id,
        {
          academicYear,
          level,
          term,
          recordDate: formatDate(recordDateIso),
          recordedBy,
          subjectsRecorded: parsedSubjects,
          averageGrade,
          gradeLabel: labelForGrade(averageGrade),
          gradePoints: parsedPoints,
          position: parsedPosition,
          totalInClass: parsedTotal,
          notes: notes.trim() || undefined,
        },
        resolvedBeneficiaryId,
        user.name,
      )
    } catch (err) {
      submitLock.release()
      setError(err instanceof UserFacingError ? err.message : 'Unable to save this academic record.')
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

  const previewGradePoints = parseStrict(gradePoints) ?? record.gradePoints

  // A record outside the reader's schools reads as missing, whichever section they came through
  if (!canReadBeneficiaryVia(['Education', 'Beneficiaries'], resolvedBeneficiaryId ?? '')) return <BeneficiaryNotFound id={resolvedBeneficiaryId} />

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <Button onClick={backTo} variant="link">
        <ArrowLeft className="size-4" /> Back to Academic Record Details
      </Button>

      <div>
        <h1 className="text-2xl font-bold text-ink">Edit Academic Record</h1>
        <p className="text-sm text-ink-soft">Update the academic performance details for this term/record.</p>
      </div>

      <BeneficiaryRecordHeader beneficiaryId={resolvedBeneficiaryId} header={headerBeneficiary} />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <form noValidate onSubmit={handleSave} className="space-y-5 rounded-xl border border-line bg-surface p-4 lg:col-span-2">
          <h2 className="text-sm font-semibold text-ink">Academic Record Details</h2>
          {error && (
            <div role="alert" className="rounded-lg border border-danger/30 bg-danger/10 px-4 py-2.5 text-sm text-danger">
              {error}
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-year`} className={labelClass}>
                Academic Year <span className="text-brand-red">*</span>
              </label>
              <Select id={`${fieldId}-year`} value={academicYear} onChange={(v) => setAcademicYear(v)}>
                {yearOptions.map((y) => (
                  <option key={y} value={y}>{y}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-level`} className={labelClass}>
                Level (Form) <span className="text-brand-red">*</span>
              </label>
              <Select id={`${fieldId}-level`} value={level} onChange={(v) => setLevel(v)}>
                {levelOptions.map((l) => (
                  <option key={l} value={l}>{l}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-term`} className={labelClass}>
                Term <span className="text-brand-red">*</span>
              </label>
              <Select id={`${fieldId}-term`} value={term} onChange={(v) => setTerm(v)}>
                {terms.map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </Select>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-date`} className={labelClass}>
                Record Date <span className="text-brand-red">*</span>
              </label>
              <DateField
                id={`${fieldId}-date`}
                value={recordDateIso}
                onChange={(iso) => {
                  setRecordDateIso(iso)
                  if (error) setError(null)
                }}
                max={localTodayIso()}
              />
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-by`} className={labelClass}>
                Recorded By <span className="text-brand-red">*</span>
              </label>
              <Select id={`${fieldId}-by`} value={recordedBy} onChange={(v) => setRecordedBy(v)}>
                {staffOptions.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-subjects`} className={labelClass}>
                Subjects Recorded <span className="text-brand-red">*</span>
              </label>
              <input
                id={`${fieldId}-subjects`}
                type="text"
                autoComplete="off"
                inputMode="numeric"
                maxLength={2}
                aria-invalid={error !== null && ((parseStrict(subjectsRecorded) ?? 0) < 1 || (parseStrict(subjectsRecorded) ?? 0) > 50) ? true : undefined}
                value={subjectsRecorded}
                onChange={(e) => {
                  setSubjectsRecorded(formatCount(e.target.value))
                  if (error) setError(null)
                }}
                className={`${inputClass} tabular-nums`}
              />
            </div>
          </div>

          <h3 className="border-t border-line pt-5 text-sm font-semibold text-ink">Performance Summary</h3>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-grade`} className={labelClass}>
                Average Grade <span className="text-brand-red">*</span>
              </label>
              <Select id={`${fieldId}-grade`} value={averageGrade} onChange={(v) => setAverageGrade(v)}>
                {gradeOptions.map((g) => (
                  <option key={g} value={g}>{g}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-points`} className={labelClass}>
                Grade Points <span className="text-brand-red">*</span>
              </label>
              <input
                id={`${fieldId}-points`}
                type="text"
                autoComplete="off"
                inputMode="decimal"
                maxLength={4}
                aria-invalid={error !== null && ((parseStrict(gradePoints) ?? -1) < 0 || (parseStrict(gradePoints) ?? 13) > 12) ? true : undefined}
                value={gradePoints}
                onChange={(e) => {
                  setGradePoints(formatDecimal(e.target.value, 1))
                  if (error) setError(null)
                }}
                className={`${inputClass} tabular-nums`}
              />
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-position`} className={labelClass}>
                Position <span className="text-brand-red">*</span>
              </label>
              <input
                id={`${fieldId}-position`}
                type="text"
                autoComplete="off"
                inputMode="numeric"
                maxLength={5}
                aria-invalid={error !== null && ((parseStrict(position) ?? 0) < 1 || (parseStrict(position) ?? 0) > (parseStrict(totalInClass) ?? Infinity)) ? true : undefined}
                value={position}
                onChange={(e) => {
                  setPosition(formatCount(e.target.value))
                  if (error) setError(null)
                }}
                className={`${inputClass} tabular-nums`}
              />
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-total`} className={labelClass}>
                Total in Class <span className="text-brand-red">*</span>
              </label>
              <input
                id={`${fieldId}-total`}
                type="text"
                autoComplete="off"
                inputMode="numeric"
                maxLength={5}
                aria-invalid={error !== null && ((parseStrict(totalInClass) ?? 0) < 1 || (parseStrict(totalInClass) ?? 0) > 10000) ? true : undefined}
                value={totalInClass}
                onChange={(e) => {
                  setTotalInClass(formatCount(e.target.value))
                  if (error) setError(null)
                }}
                className={`${inputClass} tabular-nums`}
              />
            </div>
          </div>

          <h3 className="border-t border-line pt-5 text-sm font-semibold text-ink">Notes (Optional)</h3>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-notes`} className={labelClass}>Notes or remarks about this record</label>
            <TextArea
              id={`${fieldId}-notes`}
              value={notes}
              maxLength={500}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Add any notes or remarks about this academic record..."
              rows={3}
            />
          </div>

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <Button type="button" variant="secondary" onClick={backTo}>Cancel</Button>
            <Button type="submit" variant="primary">Save Changes</Button>
          </div>
        </form>

        <div className="space-y-6">
          <div className="rounded-xl border border-line bg-surface p-4">
            <h2 className="mb-4 text-sm font-semibold text-ink">Record Summary</h2>
            <div className="rounded-lg border border-line p-4">
              <div className="flex items-center justify-between">
                <p className="text-sm font-semibold text-ink">
                  {level} &middot; {term} &middot; {academicYear}
                </p>
                {record.isCurrent && (
                  <span className="rounded-full bg-success/10 px-2.5 py-0.5 text-xs font-medium text-success">
                    Current Record
                  </span>
                )}
              </div>
              <dl className="mt-3 space-y-2.5 text-xs">
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Average Grade</dt>
                  <dd className="font-medium text-ink">{averageGrade}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Grade Points</dt>
                  <dd className="font-medium tabular-nums text-ink">{previewGradePoints.toFixed(1)}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Position</dt>
                  <dd className="font-medium tabular-nums text-ink">{position || record.position} of {totalInClass || record.totalInClass}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Subjects Recorded</dt>
                  <dd className="font-medium tabular-nums text-ink">{subjectsRecorded || record.subjectsRecorded}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Record Date</dt>
                  <dd className="font-medium tabular-nums text-ink">{recordDateIso ? formatDate(recordDateIso) : record.recordDate}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Recorded By</dt>
                  <dd className="font-medium text-ink">{recordedBy}</dd>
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
