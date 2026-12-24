import { useSubmitLock } from '@/lib/useSubmitLock'
import { canReadBeneficiaryVia } from '@/lib/authContext'
import { BeneficiaryNotFound } from '@/components/beneficiary/BeneficiaryNotFound'
import { useId, useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { readStateString } from '@/lib/routeState'
import { useOpenedRecord } from '@/features/education/useOpenedRecord'
import { BeneficiaryRecordHeader } from '@/components/beneficiary/BeneficiaryRecordHeader'
import { DateField } from '@/components/ui/DateField'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { isBeneficiaryArchived, useBeneficiaryHeader, useIsBeneficiaryArchived } from '@/lib/beneficiaryProfileStore'
import { isServerApiMode } from '@/lib/apiMode'
import { beneficiaryLevels, collegeLevels } from '@/lib/beneficiaryList'
import { currentRecordId, educationHref, saveAcademicRecord } from '@/features/education/educationRecords'
import { makeEducationId, useEducationStoreVersion } from '@/lib/educationStore'
import { gradePointsText, positionText, type AcademicRecord } from '@/lib/educationTypes'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { transcriptPeriods } from '@/lib/transcripts'
import { useTeamMembers } from '@/lib/teamMembers'
import { useSignedInUser } from '@/lib/session'
import { inputClass, labelClass } from '@/lib/formStyles'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { formatCount, formatDecimal } from '@/lib/masks'
import { formatDate, isoOfDisplay, localTodayIso } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { Select } from '@/components/ui/Select'

const years = Array.from({ length: Math.max(4, Number(localTodayIso().slice(0, 4)) - 2022) }, (_, i) => String(2023 + i))
const levels: readonly string[] = isServerApiMode
  ? [...new Set([...beneficiaryLevels, ...collegeLevels])]
  : ['Form 1', 'Form 2', 'Form 3', 'Form 4']
const terms: readonly string[] = isServerApiMode ? transcriptPeriods : ['Term 1', 'Term 2', 'Term 3']
const NO_GRADE = '—'
const letterGrades = ['A', 'A-', 'B+', 'B', 'B-', 'C+', 'C', 'C-', 'D+', 'D', 'D-', 'E']
const grades = isServerApiMode ? [NO_GRADE, ...letterGrades] : letterGrades
// Results already on the server may lie outside what the demo accepts, and must stay correctable
const limits = isServerApiMode
  ? { subjects: 100, points: 999, pointPlaces: 2, total: 100_000, notes: 4000 }
  : { subjects: 50, points: 12, pointPlaces: 1, total: 10_000, notes: 500 }
const required = isServerApiMode ? null : <span className="text-brand-red">*</span>

function labelForGrade(grade: string): string {
  const g = grade.trim().toUpperCase()
  if (g.startsWith('A')) return 'Excellent'
  if (g.startsWith('B')) return 'Very Good'
  if (g.startsWith('C')) return 'Good'
  if (g.startsWith('D')) return 'Fair'
  if (g === NO_GRADE || g === '') return isServerApiMode ? '' : 'Pending'
  return 'Needs Support'
}

const newRecord = (beneficiaryId: string): AcademicRecord => ({
  id: makeEducationId('ar'),
  beneficiaryId,
  academicYear: localTodayIso().slice(0, 4),
  level: levels[0],
  term: terms[0],
  recordDate: formatDate(localTodayIso()),
  recordedBy: '',
  subjectsRecorded: 0,
  averageGrade: grades[0],
  gradeLabel: '',
  gradePoints: null,
  position: 0,
  totalInClass: 0,
})

/** Corrects the record named in the address, or records a new term when the address names none. */
export function EditAcademicRecord() {
  const recordId = useParams().recordId?.trim() || undefined
  return <AcademicRecordEditor key={recordId ?? 'new'} recordId={recordId} />
}

function AcademicRecordEditor({ recordId }: Readonly<{ recordId: string | undefined }>) {
  useEducationStoreVersion()
  const [searchParams] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const requestedBeneficiaryId = searchParams.get('beneficiary')?.trim() || readStateString(location.state, 'beneficiaryId')
  const [blank] = useState(() => newRecord(requestedBeneficiaryId ?? ''))
  const opened = useOpenedRecord(recordId, requestedBeneficiaryId)
  const found = recordId
    ? opened
    : requestedBeneficiaryId
      ? { record: blank, beneficiaryId: requestedBeneficiaryId }
      : null
  const archived = useIsBeneficiaryArchived(found?.beneficiaryId)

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
        <p className="text-sm text-ink-soft">This academic record could not be found.{isServerApiMode && ' It may have been corrected since: open the latest one from the education tab.'}</p>
      </div>
    )
  }

  if (archived) {
    const backHref = recordId
      ? `/education/${encodeURIComponent(recordId)}?beneficiary=${encodeURIComponent(found.beneficiaryId)}`
      : educationHref(found.beneficiaryId)
    return (
      <div className="mx-auto max-w-3xl space-y-4 rounded-xl border border-line bg-surface p-6">
        <Button onClick={() => navigate(backHref, { state: { beneficiaryId: found.beneficiaryId } })} variant="link">
          <ArrowLeft className="size-4" /> Back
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
      isNew={!recordId}
      resolvedBeneficiaryId={found.beneficiaryId}
    />
  )
}

function EditAcademicRecordForm({
  record: openedRecord,
  isNew,
  resolvedBeneficiaryId,
}: {
  record: AcademicRecord
  isNew: boolean
  resolvedBeneficiaryId: string
}) {
  // The version this form was filled from, so a newer one is never overwritten unseen
  const [record] = useState(openedRecord)
  // On the server a correction replaces the results of one term and says why; the term itself is fixed
  const isCorrection = isServerApiMode && !isNew
  const [reason, setReason] = useState('')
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
  const [recordedBy, setRecordedBy] = useState(record.recordedBy || user.name)
  const [subjectsRecorded, setSubjectsRecorded] = useState(() => (isNew ? '' : String(record.subjectsRecorded)))
  const [averageGrade, setAverageGrade] = useState(record.averageGrade)
  const [gradePoints, setGradePoints] = useState(() => (record.gradePoints === null ? '' : String(record.gradePoints)))
  const [position, setPosition] = useState(() => (record.position ? String(record.position) : ''))
  const [totalInClass, setTotalInClass] = useState(() => (record.totalInClass ? String(record.totalInClass) : ''))
  const [notes, setNotes] = useState(record.notes ?? '')
  const [error, setError] = useState<string | null>(null)

  // The server always records the signed-in person
  const staffOptions = isServerApiMode ? [...new Set([record.recordedBy, user.name].filter(Boolean))] : Array.from(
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

  const outside = (raw: string, low: number, high: number) => {
    if (isServerApiMode && !raw.trim()) return false
    const n = parseStrict(raw)
    return n === null || n < low || n > high
  }

  const navigateBack = (replace = false, recordId = currentRecordId(resolvedBeneficiaryId, record)) => {
    if (isNew && !replace) {
      void navigate(educationHref(resolvedBeneficiaryId))
      return
    }
    void navigate(`/education/${encodeURIComponent(recordId)}?beneficiary=${encodeURIComponent(resolvedBeneficiaryId)}`, {
      replace,
      state: { beneficiaryId: resolvedBeneficiaryId },
    })
  }
  const backTo = () => navigateBack(false)

  const submitLock = useSubmitLock()
  const { keyFor } = useKeyedIdempotency()
  const handleSave = async (e?: FormEvent) => {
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
    // The server accepts results that are not all known yet
    const mayBlank = (raw: string) => isServerApiMode && !raw.trim()
    const fewest = isServerApiMode ? 0 : 1
    if (!mayBlank(subjectsRecorded) && (parsedSubjects === null || !Number.isInteger(parsedSubjects) || parsedSubjects < fewest || parsedSubjects > limits.subjects)) {
      setError(`Subjects recorded must be a whole number between ${fewest} and ${limits.subjects}.`)
      return
    }
    if (!mayBlank(gradePoints) && (parsedPoints === null || parsedPoints < 0 || parsedPoints > limits.points)) {
      setError(`Grade points must be between 0 and ${limits.points}.`)
      return
    }
    if (!mayBlank(position) && (parsedPosition === null || !Number.isInteger(parsedPosition) || parsedPosition < 1)) {
      setError('Class position must be a whole number of at least 1.')
      return
    }
    if (!mayBlank(totalInClass) && (parsedTotal === null || !Number.isInteger(parsedTotal) || parsedTotal < 1 || parsedTotal > limits.total)) {
      setError(`Total in class must be a whole number between 1 and ${limits.total.toLocaleString('en-GB')}.`)
      return
    }
    if (parsedPosition !== null && parsedTotal !== null && parsedPosition > parsedTotal) {
      setError('Class position cannot be greater than total in class.')
      return
    }
    if (isCorrection && !reason.trim()) {
      setError('Give the reason for this change.')
      return
    }
    if (!submitLock.claim()) return
    let savedId: string
    try {
      setError(null)
      const results: AcademicRecord = {
        ...record,
        academicYear,
        level,
        term,
        recordDate: formatDate(recordDateIso),
        recordedBy,
        subjectsRecorded: parsedSubjects ?? 0,
        averageGrade,
        gradeLabel: !isNew && averageGrade === record.averageGrade ? record.gradeLabel : labelForGrade(averageGrade),
        gradePoints: parsedPoints,
        position: parsedPosition ?? 0,
        totalInClass: parsedTotal ?? 0,
        notes: notes.trim() || undefined,
      }
      savedId = await saveAcademicRecord(resolvedBeneficiaryId, results, {
        replaces: isNew ? undefined : record,
        reason: reason.trim(),
        idempotencyKey: keyFor(JSON.stringify([results, reason.trim()])),
      })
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
    navigateBack(true, savedId)
  }

  const previewGradePoints = gradePointsText({ gradePoints: parseStrict(gradePoints) })

  // A record outside the reader's schools reads as missing, whichever section they came through
  if (!canReadBeneficiaryVia(['Education', 'Beneficiaries'], resolvedBeneficiaryId ?? '')) return <BeneficiaryNotFound id={resolvedBeneficiaryId} />

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <Button onClick={backTo} variant="link">
        <ArrowLeft className="size-4" /> {isNew ? 'Back to Education' : 'Back to Academic Record Details'}
      </Button>

      <div>
        <h1 className="text-2xl font-bold text-ink">{isNew ? 'Add Academic Record' : 'Edit Academic Record'}</h1>
        <p className="text-sm text-ink-soft">
          {isNew ? 'Record the results of one term.' : 'Update the academic performance details for this term/record.'}
        </p>
      </div>

      <BeneficiaryRecordHeader beneficiaryId={resolvedBeneficiaryId} header={headerBeneficiary} />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <form noValidate onSubmit={(e) => void handleSave(e)} className="space-y-5 rounded-xl border border-line bg-surface p-4 lg:col-span-2">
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
              <Select id={`${fieldId}-year`} disabled={isCorrection} value={academicYear} onChange={(v) => setAcademicYear(v)}>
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
              <Select id={`${fieldId}-term`} disabled={isCorrection} value={term} onChange={(v) => setTerm(v)}>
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
              <Select id={`${fieldId}-by`} disabled={isServerApiMode} value={recordedBy} onChange={(v) => setRecordedBy(v)}>
                {staffOptions.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-subjects`} className={labelClass}>
                Subjects Recorded {required}
              </label>
              <input
                id={`${fieldId}-subjects`}
                type="text"
                autoComplete="off"
                inputMode="numeric"
                maxLength={String(limits.subjects).length}
                aria-invalid={error !== null && outside(subjectsRecorded, isServerApiMode ? 0 : 1, limits.subjects) ? true : undefined}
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
                Average Grade {required}
              </label>
              <Select id={`${fieldId}-grade`} value={averageGrade} onChange={(v) => setAverageGrade(v)}>
                {gradeOptions.map((g) => (
                  <option key={g} value={g}>{g === NO_GRADE ? 'Not recorded' : g}</option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-points`} className={labelClass}>
                Grade Points {required}
              </label>
              <input
                id={`${fieldId}-points`}
                type="text"
                autoComplete="off"
                inputMode="decimal"
                maxLength={String(limits.points).length + 1 + limits.pointPlaces}
                aria-invalid={error !== null && outside(gradePoints, 0, limits.points) ? true : undefined}
                value={gradePoints}
                onChange={(e) => {
                  setGradePoints(formatDecimal(e.target.value, limits.pointPlaces))
                  if (error) setError(null)
                }}
                className={`${inputClass} tabular-nums`}
              />
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-position`} className={labelClass}>
                Position {required}
              </label>
              <input
                id={`${fieldId}-position`}
                type="text"
                autoComplete="off"
                inputMode="numeric"
                maxLength={String(limits.total).length}
                aria-invalid={error !== null && outside(position, 1, parseStrict(totalInClass) ?? Infinity) ? true : undefined}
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
                Total in Class {required}
              </label>
              <input
                id={`${fieldId}-total`}
                type="text"
                autoComplete="off"
                inputMode="numeric"
                maxLength={String(limits.total).length}
                aria-invalid={error !== null && outside(totalInClass, 1, limits.total) ? true : undefined}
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
              maxLength={limits.notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Add any notes or remarks about this academic record..."
              rows={3}
            />
          </div>

          {isCorrection && (
            <div className="space-y-1.5">
              <label htmlFor={`${fieldId}-reason`} className={labelClass}>
                Reason for the change <span className="text-brand-red">*</span>
              </label>
              <TextArea
                id={`${fieldId}-reason`}
                value={reason}
                maxLength={500}
                onChange={(e) => {
                  setReason(e.target.value)
                  if (error) setError(null)
                }}
                rows={2}
              />
            </div>
          )}

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <Button type="button" variant="secondary" onClick={backTo}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={submitLock.busy}>{isNew ? 'Add Record' : 'Save Changes'}</Button>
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
                  <dd className="font-medium tabular-nums text-ink">{previewGradePoints}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-ink-soft">Position</dt>
                  <dd className="font-medium tabular-nums text-ink">{positionText({ position: Number(position) || 0, totalInClass: Number(totalInClass) || 0 })}</dd>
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
