import { FileBadge } from 'lucide-react'
import type { AcademicRecord } from '@/lib/educationTypes'

interface Props {
  record: AcademicRecord
  lastUpdated: string
}

export function RecordInformationCard({ record, lastUpdated }: Readonly<Props>) {
  const rows = [
    { label: 'Academic Year', value: record.academicYear },
    { label: 'Term', value: record.term },
    { label: 'Recorded By', value: record.recordedBy },
    { label: 'Record Date', value: `${record.recordDate} 10:30 AM` },
    { label: 'Last Updated', value: lastUpdated },
  ]

  return (
    <div className="rounded-xl border border-line bg-surface p-4">
      <div className="mb-4 flex items-center gap-2.5">
        <span aria-hidden="true" className="flex size-8 items-center justify-center rounded-lg bg-action/10 text-action">
          <FileBadge className="size-4" />
        </span>
        <h2 className="text-sm font-semibold text-ink">Record Information</h2>
      </div>
      <dl className="space-y-2.5">
        {rows.map((row) => (
          <div key={row.label} className="flex items-center justify-between text-xs">
            <dt className="text-ink-soft">{row.label}</dt>
            <dd className="font-medium tabular-nums text-ink">{row.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}
