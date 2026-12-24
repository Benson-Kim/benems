import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/Button'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { Table, type Column } from '@/components/ui/Table'
import { errorText } from '@/lib/errors'
import { useTableSort } from '@/components/ui/useTableSort'
import { loadSchools, schoolChoicesKey, type ServerSchool } from '@/features/schools/serverSchools'

const columns: Column<ServerSchool>[] = [
  { header: 'School', accessor: (s) => <span className="font-semibold text-ink">{s.name}</span>, sortValue: (s) => s.name },
  { header: 'Code', accessor: (s) => s.code, sortValue: (s) => s.code },
  { header: 'Category', accessor: (s) => s.category, sortValue: (s) => s.category },
  { header: 'County', accessor: (s) => s.county, sortValue: (s) => s.county },
]

const none: ServerSchool[] = []

/** The schools the server lets this person see. */
export function ServerSchools() {
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const { data = none, isPending, isError, error, isFetching, refetch } = useQuery({
    queryKey: schoolChoicesKey,
    queryFn: ({ signal }) => loadSchools({ signal }),
  })
  const term = search.trim().toLowerCase()
  const matches = data.filter((s) => !term || s.name.toLowerCase().includes(term) || s.code.toLowerCase().includes(term))
  const sorting = useTableSort(matches, columns, () => setPage(1))
  const start = (page - 1) * pageSize

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold text-ink">Schools</h1>
      <SearchInput
        label="Search schools"
        value={search}
        placeholder="Search by name or code"
        onChange={(value) => {
          setSearch(value)
          setPage(1)
        }}
      />
      {isError ? (
        <div role="alert" className="space-y-3">
          <p className="text-sm text-danger">{errorText(error, 'The schools could not be loaded.')}</p>
          <Button size="sm" disabled={isFetching} onClick={() => void refetch()}>
            {isFetching ? 'Retrying…' : 'Try again'}
          </Button>
        </div>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columns}
            rows={sorting.ordered.slice(start, start + pageSize)}
            {...sorting.tableProps}
            rowKey={(s) => s.id}
            loading={isPending}
            emptyMessage="No schools match this search."
          />
          <Pagination
            page={page}
            pageSize={pageSize}
            totalItems={matches.length}
            itemLabel="schools"
            onPageChange={setPage}
            onPageSizeChange={(size) => {
              setPageSize(size)
              setPage(1)
            }}
          />
        </div>
      )}
    </div>
  )
}
