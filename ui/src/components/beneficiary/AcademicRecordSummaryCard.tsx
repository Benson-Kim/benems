import { BookMarked } from 'lucide-react'
import type { AcademicRecord } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'

interface Props {
  record: AcademicRecord
  onViewRecord?: () => void
}

export function AcademicRecordSummaryCard({ record, onViewRecord }: Readonly<Props>) {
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
    <div className="rounded-xl border border-line bg-surface p-4">
      <div className="mb-4 flex items-center gap-2.5">
        <span aria-hidden="true" className="flex size-8 items-center justify-center rounded-lg bg-action/10 text-action">
          <BookMarked className="size-4" />
        </span>
        <h2 className="text-sm font-semibold text-ink">Academic Record Summary</h2>
      </div>
      <dl className="space-y-2.5">
        {rows.map((row) => (
          <div key={row.label} className="flex items-center justify-between text-xs">
            <dt className="text-ink-soft">{row.label}</dt>
            <dd className="font-medium tabular-nums text-ink">{row.value}</dd>
          </div>
        ))}
      </dl>
      {onViewRecord && (
        <Button
          onClick={onViewRecord} className="mt-5 w-full"
        >
          View Academic Record
        </Button>
      )}
    </div>
  )
}
