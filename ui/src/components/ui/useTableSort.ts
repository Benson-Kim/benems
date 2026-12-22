import { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { sortRows, type SortState } from '@/lib/sort'
import type { Column } from './Table'

/**
 * Sorting for a list that is paged here, not by its data source: orders the
 * whole list before a page is sliced, and provides tableProps for Table.
 * onChange runs on every new order, to go back to the first page.
 */
export function useTableSort<T>(rows: readonly T[], columns: readonly Column<T>[], onChange?: () => void) {
  const [sort, setSort] = useState<SortState | null>(null)

  const sortValue = sort
    ? columns.find((c) => c.sortValue && (c.sortKey ?? c.header) === sort.key)?.sortValue
    : undefined
  if (sort && !sortValue) {
    setSort(null)
  }
  const activeSort = sort && sortValue ? sort : null
  const sortDir = activeSort?.dir

  const onChangeRef = useRef(onChange)
  const columnsRef = useRef(columns)
  const activeSortRef = useRef(activeSort)
  useLayoutEffect(() => {
    onChangeRef.current = onChange
    columnsRef.current = columns
    activeSortRef.current = activeSort
  }, [onChange, columns, activeSort])

  const ordered = useMemo(
    () => (sortValue && sortDir ? sortRows(rows, sortValue, sortDir) : rows),
    [rows, sortValue, sortDir],
  )

  const onSortChange = useCallback((next: SortState | null) => {
    const valid =
      next &&
      (next.dir === 'asc' || next.dir === 'desc') &&
      columnsRef.current.some((c) => c.sortValue && (c.sortKey ?? c.header) === next.key)
        ? next
        : null
    const prev = activeSortRef.current
    if (valid?.key === prev?.key && valid?.dir === prev?.dir) return
    activeSortRef.current = valid
    setSort(valid)
    onChangeRef.current?.()
  }, [])

  const tableProps = useMemo(
    () => ({ sort: activeSort, onSortChange }),
    [activeSort, onSortChange],
  )

  return {
    sort: activeSort,
    ordered,
    tableProps,
  }
}
