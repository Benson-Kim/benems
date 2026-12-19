import { BookMarked } from 'lucide-react'
import type { AcademicRecord } from '@/lib/educationTypes'

interface Props {
  record: AcademicRecord
  onViewRecord?: () => void
}

export function AcademicRecordSummaryCard({ record, onViewRecord }: Props) {
  const rows = [
    { label: 'Academic Year', value: record.academicYear },
    { label: 'Form', value: record.level },
    { label: 'Term', value: record.term },
    { label: 'Record Date', value: record.recordDate },
    { label: 'Recorded By', value: record.recordedBy },
    { label: 'Average Grade', value: record.averageGrade },
    { label: 'Grade Points', value: record.gradePoints.toFixed(1) },
    { label: 'Position', value: `${record.position} of ${record.totalInClass}` },
    { label: 'Subjects Recorded', value: `${record.subjectsRecorded}` },
  ]

  return (
    <div className="rounded-xl border border-line bg-surface p-5">
      <div className="mb-4 flex items-center gap-2.5">
        <span className="flex size-8 items-center justify-center rounded-lg bg-violet-100 text-violet-600">
          <BookMarked className="size-4" />
        </span>
        <h2 className="text-base font-semibold text-ink">Academic Record Summary</h2>
      </div>
      <dl className="space-y-3.5">
        {rows.map((row) => (
          <div key={row.label} className="flex items-center justify-between text-sm">
            <dt className="text-ink-soft">{row.label}</dt>
            <dd className="font-medium text-ink">{row.value}</dd>
          </div>
        ))}
      </dl>
      {onViewRecord && (
        <button
          onClick={onViewRecord}
          className="mt-5 w-full rounded-lg border border-line py-2 text-sm font-medium text-ink hover:bg-surface-muted"
        >
          View Academic Record
        </button>
      )}
    </div>
  )
}
