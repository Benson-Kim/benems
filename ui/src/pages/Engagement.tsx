import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Activity, Home, PhoneOff, School } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatTile } from '@/components/dashboard/StatTile'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { EngagementTypeLabel } from '@/components/engagement/EngagementTypeLabel'
import { beneficiaryCode } from '@/lib/beneficiaryList'
import {
  contactWindowDays,
  engagementTypes,
  getEngagementStaff,
  fetchEngagements,
  fetchEngagementSummary,
  type EngagementQuery,
  type EngagementRow,
} from '@/lib/engagement'
import { stacked } from '@/components/programme/cells'
import { formatDate, formatMonth } from '@/lib/dates'

type Filters = Pick<EngagementQuery, 'search' | 'type' | 'staff'>

const defaultFilters: Filters = { search: '', type: 'all', staff: 'all' }

const columns: Column<EngagementRow>[] = [
  { header: 'Date', sortKey: 'date', accessor: (r) => <span className="whitespace-nowrap tabular-nums">{formatDate(r.date)}</span> },
  {
    header: 'Beneficiary',
    sortKey: 'beneficiary',
    accessor: ({ beneficiary: b }) => <BeneficiaryIdentity initials={b.initials} name={b.name} detail={beneficiaryCode(b)} />,
  },
  { header: 'Type', sortKey: 'type', accessor: (r) => stacked(<EngagementTypeLabel type={r.type} />, `Recorded by ${r.staff}`) },
  { header: 'Summary', sortKey: 'summary', accessor: (r) => r.summary, className: 'min-w-64' },
]

export function Engagement() {
  const navigate = useNavigate()
  const [filters, setFilters] = useState<Filters>(defaultFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)

  const summary = useQuery({ queryKey: ['engagement-summary'], queryFn: fetchEngagementSummary })

  const query: EngagementQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['engagements', query],
    queryFn: () => fetchEngagements(query),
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
        <h1 className="text-2xl font-bold text-ink">Engagement</h1>
        <p className="text-sm text-ink-soft">Visits, calls and mentorship sessions, newest first.</p>
      </div>

      {summary.isError && (
        <p role="alert" className="text-sm text-danger">Summary figures could not be loaded.</p>
      )}
      {summary.data && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile label="Engagements" value={summary.data.thisMonth} hint={formatMonth(summary.data.asOf)} icon={Activity} />
          <StatTile label="Home visits" value={summary.data.homeVisits} hint={formatMonth(summary.data.asOf)} icon={Home} />
          <StatTile label="School visits" value={summary.data.schoolVisits} hint={formatMonth(summary.data.asOf)} icon={School} />
          <StatTile
            label="No recent contact"
            value={summary.data.noRecentContact}
            hint={`Over ${contactWindowDays} days as of ${formatDate(summary.data.asOf)}`}
            icon={PhoneOff}
          />
        </div>
      )}
      {summary.data && (
        <p className="text-sm text-ink-soft">
          Engagements and visits above are counted for {formatMonth(summary.data.asOf)} only.{' '}
          {summary.data.newest
            ? `The newest engagement on record is from ${formatDate(summary.data.newest)}; the list below shows them all.`
            : 'No engagements are on record yet.'}
        </p>
      )}

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search engagements"
          value={filters.search}
          placeholder="Search by name or beneficiary ID"
          onChange={(search) => updateFilters({ search })}
        />
        <FilterSelect
          label="Type"
          allLabel="All types"
          value={filters.type}
          options={engagementTypes}
          onChange={(type) => updateFilters({ type })}
          className="md:w-52"
        />
        <FilterSelect
          label="Recorded by"
          allLabel="All staff"
          value={filters.staff}
          options={getEngagementStaff()}
          onChange={(staff) => updateFilters({ staff })}
          className="md:w-52"
        />
      </div>

      {isError ? (
        <p className="text-sm text-danger">Engagements could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columns}
            rows={data?.rows ?? []}
            rowKey={(r) => r.id}
            loading={isPending}
            emptyMessage="No engagements match these filters."
            onRowClick={(r) => navigate(`/beneficiaries/${encodeURIComponent(r.beneficiary.id)}?tab=engagement`)}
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
            itemLabel="engagements"
          />
        </div>
      )}
    </div>
  )
}
