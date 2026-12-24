import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { AlertCircle, FileCheck, GraduationCap, TrendingDown } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatTile } from '@/components/dashboard/StatTile'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { ProgressChange } from '@/components/education/ProgressChange'
import { ReportCardBadge } from '@/components/education/ReportCardBadge'
import { beneficiaryCode } from '@/lib/beneficiaryList'
import { canAccessSection } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import {
  currentTerm,
  fetchEducationProgress,
  getEducationSchools,
  fetchEducationSummary,
  progressTrends,
  reportCardStates,
  type EducationProgressQuery,
  type EducationProgressRow,
} from '@/lib/educationProgress'

type Filters = Pick<EducationProgressQuery, 'search' | 'school' | 'trend' | 'reportCard'>

const defaultFilters: Filters = { search: '', school: 'all', trend: 'all', reportCard: 'all' }

const columns: Column<EducationProgressRow>[] = [
  {
    header: 'Beneficiary',
    sortKey: 'name',
    accessor: ({ beneficiary: b }) => <BeneficiaryIdentity initials={b.initials} name={b.name} detail={beneficiaryCode(b)} />,
  },
  { header: 'School', sortKey: 'school', accessor: (r) => r.beneficiary.school },
  { header: 'Level', sortKey: 'level', accessor: (r) => r.beneficiary.level },
  { header: 'Latest Results', sortKey: 'latest', accessor: (r) => r.latest?.term ?? <span className="text-ink-soft">None yet</span> },
  {
    header: 'Mean Score',
    sortKey: 'score',
    accessor: (r) => (r.latest ? <span className="tabular-nums">{`${r.latest.grade} (${r.latest.score}%)`}</span> : '—'),
  },
  { header: 'Change', sortKey: 'change', accessor: (r) => (r.latest ? <ProgressChange trend={r.trend} change={r.change} /> : '—') },
  { header: `Report Card (${currentTerm})`, sortKey: 'reportCard', accessor: (r) => <ReportCardBadge state={r.reportCard} /> },
]

export function EducationProgress() {
  const user = useSignedInUser()
  const canViewBeneficiaries = canAccessSection(user, 'Beneficiaries')
  const navigate = useNavigate()
  const [filters, setFilters] = useState<Filters>(defaultFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)

  const summary = useQuery({ queryKey: ['education-summary'], queryFn: fetchEducationSummary })

  const query: EducationProgressQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['education-progress', query],
    queryFn: () => fetchEducationProgress(query),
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
        <h1 className="text-2xl font-bold text-ink">Education</h1>
        <p className="text-sm text-ink-soft">Latest results and report cards for {currentTerm}.</p>
      </div>

      {summary.isError && (
        <p role="alert" className="text-sm text-danger">Summary figures could not be loaded.</p>
      )}
      {summary.data && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile label="In school" value={summary.data.tracked} hint="Active, follow-up and on hold" icon={GraduationCap} />
          <StatTile label="Report cards in" value={summary.data.reportCardsReceived} hint={currentTerm} icon={FileCheck} />
          <StatTile label="Report cards missing" value={summary.data.reportCardsMissing} hint={currentTerm} icon={AlertCircle} />
          <StatTile label="Declining" value={summary.data.declining} hint="Down 2 or more points since last term" icon={TrendingDown} />
        </div>
      )}

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search beneficiaries"
          value={filters.search}
          placeholder="Search by name or beneficiary ID"
          onChange={(search) => updateFilters({ search })}
        />
        <FilterSelect
          label="School"
          allLabel="All schools"
          value={filters.school}
          options={getEducationSchools()}
          onChange={(school) => updateFilters({ school })}
          className="md:w-60"
        />
        <FilterSelect
          label="Change"
          allLabel="Any change"
          value={filters.trend}
          options={progressTrends}
          onChange={(trend) => updateFilters({ trend })}
          className="md:w-44"
        />
        <FilterSelect
          label="Report card"
          allLabel="Any report card"
          value={filters.reportCard}
          options={reportCardStates}
          onChange={(reportCard) => updateFilters({ reportCard })}
          className="md:w-48"
        />
      </div>

      {isError ? (
        <p className="text-sm text-danger">Education results could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columns}
            rows={data?.rows ?? []}
            rowKey={(r) => r.beneficiary.id}
            loading={isPending}
            emptyMessage="No beneficiaries match these filters."
            onRowClick={canViewBeneficiaries ? (r) => navigate(`/beneficiaries/${encodeURIComponent(r.beneficiary.id)}?tab=education`) : undefined}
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
            itemLabel="beneficiaries"
          />
        </div>
      )}
    </div>
  )
}
