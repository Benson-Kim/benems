import { useCallback, useMemo, useState } from 'react'
import { Pagination } from './Pagination'
import type { Column } from './Table'
import { useTableSort } from './useTableSort'

const emptyColumns: readonly Column<unknown>[] = []

/**
 * A list paged here. Pass the table's columns to sort the whole list (by the
 * columns' sortValue) before a page is cut, and spread sortProps on the Table.
 */
export function usePagedRows<T>(rows: readonly T[], itemLabel: string, columns: readonly Column<T>[] = emptyColumns) {
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const firstPage = useCallback(() => setPage(1), [])
  const sorting = useTableSort(rows, columns, firstPage)
  const { ordered } = sorting
  const pageCount = Math.max(1, Math.ceil(ordered.length / pageSize))
  const safePage = Math.min(Math.max(1, page), pageCount)
  if (safePage !== page) setPage(safePage)
  const start = (safePage - 1) * pageSize
  const pageRows = useMemo(() => ordered.slice(start, start + pageSize), [ordered, start, pageSize])

  const handlePageChange = useCallback(
    (next: number) => {
      if (!Number.isFinite(next)) return
      setPage(Math.min(Math.max(1, Math.floor(next)), pageCount))
    },
    [pageCount],
  )

  const handlePageSizeChange = useCallback(
    (size: number) => {
      if (!Number.isFinite(size) || size < 1) return
      const safeSize = Math.floor(size)
      if (safeSize === pageSize) return
      setPageSize(safeSize)
      setPage(1)
    },
    [pageSize],
  )

  const pagination = useMemo(
    () => (
      <Pagination
        page={safePage}
        pageSize={pageSize}
        totalItems={ordered.length}
        onPageChange={handlePageChange}
        onPageSizeChange={handlePageSizeChange}
        itemLabel={itemLabel}
      />
    ),
    [safePage, pageSize, ordered.length, handlePageChange, handlePageSizeChange, itemLabel],
  )

  return {
    rows: pageRows,
    sortProps: sorting.tableProps,
    firstPage,
    pagination,
  }
}
