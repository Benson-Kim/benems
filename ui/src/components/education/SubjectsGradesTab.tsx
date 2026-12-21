import { useState } from 'react'
import { Table, type Column } from '@/components/ui/Table'
import { useTableSort } from '@/components/ui/useTableSort'
import type { Subject } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'

interface Props {
  subjects: Subject[]
  initialVisibleCount?: number
}

export function SubjectsGradesTab({ subjects, initialVisibleCount = 8 }: Readonly<Props>) {
  const [showAll, setShowAll] = useState(false)
  const columns: Column<Subject>[] = [
    { header: 'Subject', accessor: (s) => s.name, sortValue: (s) => s.name },
    { header: 'Score (%)', accessor: (s) => s.score, sortValue: (s) => s.score },
    { header: 'Grade', accessor: (s) => s.grade, sortValue: (s) => s.grade },
    { header: 'Grade Points', accessor: (s) => s.gradePoints.toFixed(1), sortValue: (s) => s.gradePoints },
  ]
  const sorting = useTableSort(columns)
  const sorted = sorting.apply(subjects)
  const visible = showAll ? sorted : sorted.slice(0, initialVisibleCount)

  return (
    <div className="space-y-4">
      <Table columns={columns} rows={visible} {...sorting.tableProps} rowKey={(s) => s.id} emptyMessage="No subjects recorded for this term." />
      <div className="flex items-center justify-between">
        <p className="text-sm text-ink-soft">
          Showing <span className="font-medium text-ink">1</span> to{' '}
          <span className="font-medium text-ink">{visible.length}</span> of{' '}
          <span className="font-medium text-ink">{subjects.length}</span> subjects
        </p>
        {subjects.length > initialVisibleCount && (
          <Button
            onClick={() => setShowAll((v) => !v)}
          >
            {showAll ? 'Show fewer subjects' : 'View all subjects'}
          </Button>
        )}
      </div>
    </div>
  )
}
