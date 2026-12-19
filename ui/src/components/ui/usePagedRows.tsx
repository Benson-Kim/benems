import { useState } from 'react'
import { Pagination } from './Pagination'

export function usePagedRows<T>(rows: readonly T[], itemLabel: string) {
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const start = (page - 1) * pageSize

  return {
    rows: rows.slice(start, start + pageSize),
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
