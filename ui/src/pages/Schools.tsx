import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { FileX, GraduationCap, School, Users } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { stacked } from '@/components/programme/cells'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatTile } from '@/components/dashboard/StatTile'
import { beneficiariesAtSchool } from '@/lib/beneficiaryList'
import { countText } from '@/lib/counted'
import { canAccessSection } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { currentTerm } from '@/lib/educationProgress'
import {
  fetchSchools,
  fetchSchoolSummary,
  schoolCategories,
  schoolCounties,
  type SchoolQuery,
  type SchoolRow,
} from '@/lib/schools'

type Filters = Pick<SchoolQuery, 'search' | 'county' | 'category'>

const defaultFilters: Filters = { search: '', county: 'all', category: 'all' }

function ReportCards({ school }: { school: SchoolRow }) {
  if (!school.enrolled) return <span className="text-ink-soft">None due</span>
  const missing = school.reportCardsReceived < school.enrolled
  return (
    <span className={`whitespace-nowrap tabular-nums ${missing ? 'font-medium text-warning' : ''}`}>
      {school.reportCardsReceived} of {school.enrolled} received
    </span>
  )
}

const columns: Column<SchoolRow>[] = [
  {
    header: 'School',
    sortKey: 'name',
    accessor: (s) => (
      <div>
        <p className="font-semibold text-ink">{s.name}</p>
        <p className="text-xs text-ink-soft">
          {s.id} · {s.county}
        </p>
      </div>
    ),
  },
  { header: 'Category', sortKey: 'category', accessor: (s) => stacked(s.category, s.type) },
  { header: 'Enrolled', sortKey: 'enrolled', accessor: (s) => <span className="tabular-nums">{s.enrolled}</span>, align: 'right' },
  {
    header: 'Average Score',
    sortKey: 'averageScore',
    accessor: (s) =>
      s.averageScore === null ? (
        <span className="text-ink-soft">No results</span>
      ) : (
        <span className="tabular-nums">{s.averageScore}</span>
      ),
    align: 'right',
  },
  { header: 'Report Cards', accessor: (s) => <ReportCards school={s} /> },
]

export function Schools() {
  const user = useSignedInUser()
  const canViewBeneficiaries = canAccessSection(user, 'Beneficiaries')
  const navigate = useNavigate()
  const [filters, setFilters] = useState<Filters>(defaultFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)

  const summary = useQuery({ queryKey: ['school-summary'], queryFn: fetchSchoolSummary })

  const query: SchoolQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['schools', query],
    queryFn: () => fetchSchools(query),
    placeholderData: keepPreviousData,
  })

  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize))
  if (data && !isPlaceholderData && page > lastPage) {
    setPage(lastPage)
  }

  const updateFilters = (next: Partial<Filters>) => {
    setFilters((current) => ({ ...current, ...next }))
    setPage(1)
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Schools</h1>
        <p className="text-sm text-ink-soft">Partner schools, with enrolment and {currentTerm} results.</p>
      </div>

      {summary.isError && (
        <p role="alert" className="text-sm text-danger">Summary figures could not be loaded.</p>
      )}
      {summary.data && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile
            label="Partner schools"
            value={summary.data.total}
            hint={`Across ${countText(summary.data.counties, 'county', 'counties')}`}
            icon={School}
          />
          <StatTile label="Beneficiaries enrolled" value={summary.data.enrolled} hint="Active, follow-up and on hold" icon={Users} />
          <StatTile
            label="Average score"
            value={summary.data.averageScore ?? '—'}
            hint={`${currentTerm} report cards`}
            icon={GraduationCap}
          />
          <StatTile label="Report cards missing" value={summary.data.reportCardsMissing} hint={currentTerm} icon={FileX} />
        </div>
      )}

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search schools"
          value={filters.search}
          placeholder="Search by school or county"
          onChange={(search) => updateFilters({ search })}
        />
        <FilterSelect
          label="County"
          allLabel="All counties"
          value={filters.county}
          options={schoolCounties}
          onChange={(county) => updateFilters({ county })}
          className="md:w-52"
        />
        <FilterSelect
          label="Category"
          allLabel="All categories"
          value={filters.category}
          options={schoolCategories}
          onChange={(category) => updateFilters({ category })}
          className="md:w-52"
        />
      </div>

      {isError ? (
        <p className="text-sm text-danger">Schools could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columns}
            rows={data?.rows ?? []}
            rowKey={(s) => s.id}
            loading={isPending}
            emptyMessage="No schools match these filters."
            onRowClick={canViewBeneficiaries ? (s) => navigate(beneficiariesAtSchool(s.name)) : undefined}
            sort={sort}
            onSortChange={(next) => {
              setSort(next)
              setPage(1)
            }}
          />
          <Pagination
            page={page}
            pageSize={pageSize}
            totalItems={data?.total ?? 0}
            onPageChange={setPage}
            onPageSizeChange={(s) => {
              setPageSize(s)
              setPage(1)
            }}
            itemLabel="schools"
          />
        </div>
      )}
    </div>
  )
}
