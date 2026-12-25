import { RowAction } from '@/components/ui/RecordActions'
import type { Column } from '@/components/ui/Table'

export interface Step {
  label: string
  run: () => void
  danger?: boolean
}

/** An actions column, left out when no row offers this person anything. */
export function stepsColumn<T>(rows: readonly T[], stepsFor: (row: T) => (Step | false)[], busy: boolean): Column<T>[] {
  const offered = (row: T) => stepsFor(row).filter((step) => step !== false)
  if (!rows.some((row) => offered(row).length > 0)) return []
  return [
    {
      header: 'Actions',
      align: 'right',
      accessor: (row) => (
        <span className="flex justify-end gap-1">
          {offered(row).map(({ label, run, danger }) => (
            <RowAction key={label} label={label} danger={danger} disabled={busy} onClick={run} />
          ))}
        </span>
      ),
    },
  ]
}
