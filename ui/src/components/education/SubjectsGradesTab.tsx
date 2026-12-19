import { useState } from 'react'
import { Table, type Column } from '@/components/ui/Table'
import type { Subject } from '@/lib/educationTypes'

interface Props {
  subjects: Subject[]
  initialVisibleCount?: number
}

export function SubjectsGradesTab({ subjects, initialVisibleCount = 8 }: Props) {
  const [showAll, setShowAll] = useState(false)
  const visible = showAll ? subjects : subjects.slice(0, initialVisibleCount)

  const columns: Column<Subject>[] = [
    { header: 'Subject', accessor: (s) => s.name },
    { header: 'Score (%)', accessor: (s) => s.score },
    { header: 'Grade', accessor: (s) => s.grade },
    { header: 'Grade Points', accessor: (s) => s.gradePoints.toFixed(1) },
  ]

  return (
    <div className="space-y-4">
      <Table columns={columns} rows={visible} rowKey={(s) => s.id} emptyMessage="No subjects recorded for this term." />
      <div className="flex items-center justify-between">
        <p className="text-sm text-ink-soft">
          Showing <span className="font-medium text-ink">1</span> to{' '}
          <span className="font-medium text-ink">{visible.length}</span> of{' '}
          <span className="font-medium text-ink">{subjects.length}</span> subjects
        </p>
        {subjects.length > initialVisibleCount && (
          <button
            onClick={() => setShowAll((v) => !v)}
            className="rounded-lg border border-line bg-surface px-3.5 py-2 text-sm font-medium text-ink hover:bg-surface-muted"
          >
            {showAll ? 'Show fewer subjects' : 'View all subjects'}
          </button>
        )}
      </div>
    </div>
  )
}
