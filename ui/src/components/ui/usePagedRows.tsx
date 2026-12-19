import { useState } from 'react'
import { Pagination } from './Pagination'
import type { Column } from './Table'
import { useTableSort } from './useTableSort'

/**
 * A list paged here. Pass the table's columns to sort the whole list (by the
 * columns' sortValue) before a page is cut, and spread sortProps on the Table.
 */
export function usePagedRows<T>(rows: readonly T[], itemLabel: string, columns: readonly Column<T>[] = []) {
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const sorting = useTableSort(columns, () => setPage(1))
  const start = (page - 1) * pageSize

  return {
    rows: sorting.apply(rows).slice(start, start + pageSize),
    sortProps: sorting.tableProps,
    firstPage: () => setPage(1),
    pagination: (
      <Pagination
        page={page}
        pageSize={pageSize}
        totalItems={rows.length}
        onPageChange={setPage}
        onPageSizeChange={(size) => {
          setPageSize(size)
          setPage(1)
        }}
        itemLabel={itemLabel}
      />
    ),
  }
}
