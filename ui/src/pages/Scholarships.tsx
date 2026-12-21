import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Award, CalendarRange, ClipboardList, Gavel, Info } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatusPill } from '@/components/ui/StatusPill'
import { StatTile } from '@/components/dashboard/StatTile'
import { BarList } from '@/components/dashboard/BarList'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { ApplicationReviewPanel } from '@/components/scholarships/ApplicationReviewPanel'
import { named, stacked } from '@/components/programme/cells'
import { formatDate } from '@/lib/dates'
import {
  applicationStates,
  applicationStateStyles,
  awardStateStyles,
  cycleDetails,
  fetchScholarshipApplications,
  fetchScholarshipSummary,
  scholarshipCycles,
  type ScholarshipApplicationRow,
  type ScholarshipQuery,
} from '@/lib/scholarships'

type Filters = Pick<ScholarshipQuery, 'search' | 'cycle' | 'state'>

const defaultFilters: Filters = { search: '', cycle: 'all', state: 'all' }

const columns: Column<ScholarshipApplicationRow>[] = [
  {
    header: 'Graduate',
    sortKey: 'graduate',
    accessor: (a) => <BeneficiaryIdentity initials={a.initials} name={a.graduate} detail={a.graduateId} />,
  },
  { header: 'Course', sortKey: 'course', accessor: (a) => named(a.course, a.cycle) },
  {
    header: 'Submission',
    sortKey: 'received',
    accessor: (a) => (
      <div className="text-xs text-ink-soft tabular-nums">
        <p className="text-sm">
          {a.received ? <span className="whitespace-nowrap text-ink">{formatDate(a.received)}</span> : 'Not submitted'}
        </p>
        <p className={a.itemsReceived < a.itemsRequired ? 'text-warning' : ''}>
          {a.itemsReceived} of {a.itemsRequired} required items
        </p>
        <p>{a.reviewers === 0 ? 'No reviewer' : `${a.recommendations} of ${a.reviewers} recommendations`}</p>
      </div>
    ),
  },
  {
    header: 'State',
    sortKey: 'state',
    accessor: (a) =>
      stacked(
        <StatusPill label={a.state} tone={applicationStateStyles[a.state]} />,
        a.award && (
          <>
            Award <StatusPill label={a.award.state} tone={awardStateStyles[a.award.state]} />
          </>
        ),
      ),
  },
]

export function Scholarships() {
  const [filters, setFilters] = useState<Filters>(defaultFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)
  const [reviewing, setReviewing] = useState<ScholarshipApplicationRow | null>(null)

  const summary = useQuery({ queryKey: ['scholarship-summary'], queryFn: fetchScholarshipSummary })

  const query: ScholarshipQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['scholarship-applications', query],
    queryFn: () => fetchScholarshipApplications(query),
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

  const open = summary.data?.openCycle

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Scholarships</h1>
        <p className="text-sm text-ink-soft">Applications by cycle, their review state and the awards they led to.</p>
      </div>

      {summary.isError && (
        <p role="alert" className="text-sm text-danger">Summary figures could not be loaded.</p>
      )}
      {summary.data && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile
            label="Open cycle"
            value={open ?? 'None'}
            hint={open ? `Closes ${formatDate(cycleDetails[open].closes)}` : 'No cycle is taking applications'}
            icon={CalendarRange}
          />
          <StatTile
            label="In review"
            value={summary.data.inReview}
            hint="Submitted, under review or needing information"
            icon={ClipboardList}
          />
          <StatTile label="Decision ready" value={summary.data.decisionReady} hint="Recommendations complete" icon={Gavel} />
          <StatTile
            label="Active holders"
            value={summary.data.activeHolders}
            hint={
              summary.data.activeIncompleteDates > 0
                ? `${summary.data.activeIncompleteDates} more with incomplete award dates`
                : 'Award dates include today'
            }
            icon={Award}
          />
        </div>
      )}

      <div className="flex items-start gap-2.5 rounded-lg bg-action/5 px-4 py-3.5 text-sm text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" />
        <p>
          Final decisions are on hold until the board ratifies the scholarship policy. A decision needs at least one
          completed recommendation and an approver who did not review that revision.
        </p>
      </div>

      {summary.data && (
        <div className="grid gap-4 lg:grid-cols-2">
          {summary.data.workload.map((w) => (
            <BarList
              key={w.cycle}
              title={`${w.cycle} (${cycleDetails[w.cycle].state}), ${w.total} applications`}
              items={w.byState}
              total={w.total}
            />
          ))}
        </div>
      )}

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search applications"
          value={filters.search}
          placeholder="Search by name or KH code"
          onChange={(search) => updateFilters({ search })}
        />
        <FilterSelect
          label="Cycle"
          allLabel="All cycles"
          value={filters.cycle}
          options={scholarshipCycles}
          onChange={(cycle) => updateFilters({ cycle })}
          className="md:w-44"
        />
        <FilterSelect
          label="State"
          allLabel="All states"
          value={filters.state}
          options={applicationStates}
          onChange={(state) => updateFilters({ state })}
          className="md:w-52"
        />
      </div>

      {isError ? (
        <p className="text-sm text-danger">Applications could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columns}
            rows={data?.rows ?? []}
            rowKey={(a) => a.id}
            onRowClick={setReviewing}
            loading={isPending}
            emptyMessage="No applications match these filters."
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
            itemLabel="applications"
          />
        </div>
      )}
      {reviewing && <ApplicationReviewPanel key={reviewing.id} application={reviewing} onClose={() => setReviewing(null)} />}
    </div>
  )
}
