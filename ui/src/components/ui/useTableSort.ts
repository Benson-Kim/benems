import { useState } from 'react'
import { sortRows, type SortState } from '@/lib/sort'
import type { Column } from './Table'

/**
 * Sorting for a list that is paged here, not by its data source: order the
 * whole list with apply() before slicing a page, and spread tableProps on the
 * Table. onChange runs on every new order, to go back to the first page.
 */
export function useTableSort<T>(columns: readonly Column<T>[], onChange?: () => void) {
  const [sort, setSort] = useState<SortState | null>(null)
  const apply = (rows: readonly T[]): T[] => {
    const col = sort && columns.find((c) => (c.sortKey ?? c.header) === sort.key)
    return sort && col?.sortValue ? sortRows(rows, col.sortValue, sort.dir) : [...rows]
  }
  return {
    sort,
    apply,
    tableProps: {
      sort,
      onSortChange: (next: SortState | null) => {
        setSort(next)
        onChange?.()
      },
    },
  }
}
