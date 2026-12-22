import { useState } from 'react'
import { Table, type Column } from '@/components/ui/Table'
import { useTableSort } from '@/components/ui/useTableSort'
import type { Subject } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { gradeRank } from '@/lib/sort'

interface Props {
  subjects: Subject[]
  initialVisibleCount?: number
}

const subjectColumns: Column<Subject>[] = [
  { header: 'Subject', accessor: (s) => s.name, sortValue: (s) => s.name },
  { header: 'Score (%)', accessor: (s) => s.score, sortValue: (s) => s.score },
  { header: 'Grade', accessor: (s) => s.grade, sortValue: (s) => gradeRank(s.grade) },
  { header: 'Grade Points', accessor: (s) => s.gradePoints.toFixed(1), sortValue: (s) => s.gradePoints },
]

export function SubjectsGradesTab({ subjects, initialVisibleCount = 8 }: Readonly<Props>) {
  const [showAll, setShowAll] = useState(false)
  const sorting = useTableSort(subjects, subjectColumns)
  const visible = showAll ? sorting.ordered : sorting.ordered.slice(0, initialVisibleCount)

  return (
    <div className="space-y-4">
      <Table columns={subjectColumns} rows={visible} {...sorting.tableProps} rowKey={(s) => s.id} emptyMessage="No subjects recorded for this term." />
      <div className="flex items-center justify-between">
        <p className="text-sm text-ink-soft">
          Showing <span className="font-medium text-ink">{visible.length === 0 ? 0 : 1}</span> to{' '}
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
