import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { BookOpenCheck, Flag, GraduationCap, Info, PauseCircle } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatusPill } from '@/components/ui/StatusPill'
import { StatTile } from '@/components/dashboard/StatTile'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { formatDate } from '@/lib/dates'
import {
  coverageWindows,
  currentEnrolments,
  enrolmentStates,
  enrolmentStateStyles,
  fetchGraduates,
  fetchGraduateSummary,
  graduateStatuses,
  graduateStatusStyles,
  latestUpdate,
  windowStart,
  type AcademicCoverage,
  type CoverageWindow,
  type GraduateQuery,
  type GraduateRow,
} from '@/lib/graduates'
import { Select } from '@/components/ui/Select'

type Filters = Pick<GraduateQuery, 'search' | 'status' | 'enrolment'>

const defaultFilters: Filters = { search: '', status: 'all', enrolment: 'all' }

function coverageValue({ covered, enrolled }: AcademicCoverage) {
  return enrolled === 0 ? '—' : `${Math.round((covered / enrolled) * 100)}%`
}

function coverageHint({ covered, enrolled, unknown, window }: AcademicCoverage) {
  const base = `${covered} of ${enrolled} in study updated in the last ${window} days`
  return unknown > 0 ? `${base}; ${unknown} with no update on record` : base
}

function StudyCell({ row, since }: { row: GraduateRow; since: string }) {
  const current = currentEnrolments(row)
  const shown = current[0] ?? row.enrolments.at(-1)
  if (!shown) return <span className="text-ink-soft">Not enrolled</span>
  const others = (current.length ? current : row.enrolments).length - 1
  const last = latestUpdate(current.length ? current : row.enrolments)
  const stale = last !== null && current.length > 0 && last < since
  return (
    <div>
      <p className="text-ink">{shown.course}</p>
      <p className="text-xs text-ink-soft">
        {shown.institution}
        {others > 0 && `, +${others} more`}
      </p>
      <StatusPill label={shown.state} tone={enrolmentStateStyles[shown.state]} />
      <p className={`mt-1 text-xs tabular-nums ${stale ? 'text-warning' : 'text-ink-soft'}`}>
        {last ? `Updated ${formatDate(last)}` : 'Last update unknown'}
      </p>
    </div>
  )
}

function columnsFor(since: string): Column<GraduateRow>[] {
  return [
    { header: 'Graduate', sortKey: 'name', accessor: (g) => <BeneficiaryIdentity initials={g.initials} name={g.name} detail={g.id} /> },
    {
      header: 'Former School',
      sortKey: 'formerSchool',
      accessor: (g) => (
        <div>
          <p className="text-ink">{g.formerSchool}</p>
          {g.kcseYear !== null && <p className="text-xs text-ink-soft">KCSE {g.kcseYear}</p>}
        </div>
      ),
    },
    { header: 'Study', accessor: (g) => <StudyCell row={g} since={since} /> },
    {
      header: 'Follow-up',
      sortKey: 'followUp',
      accessor: (g) =>
        g.followUp ? (
          <div>
            <p className="text-ink">{g.followUp.reason}</p>
            <p className="text-xs text-ink-soft">Owner: {g.followUp.owner}</p>
          </div>
        ) : (
          <span className="text-ink-soft">—</span>
        ),
    },
    { header: 'Status', sortKey: 'status', accessor: (g) => <StatusPill label={g.status} tone={graduateStatusStyles[g.status]} /> },
    {
      header: 'Last Edit',
      sortKey: 'lastEdit',
      accessor: (g) => (
        <div className="text-xs text-ink-soft">
          <p className="text-sm text-ink">{g.editor}</p>
          <p className="whitespace-nowrap tabular-nums">
            {formatDate(g.editedOn)} · v{g.version}
          </p>
        </div>
      ),
    },
  ]
}

export function Graduates() {
  const [filters, setFilters] = useState<Filters>(defaultFilters)
  const [updateWindow, setUpdateWindow] = useState<CoverageWindow>(90)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)

  const summary = useQuery({ queryKey: ['graduate-summary', updateWindow], queryFn: () => fetchGraduateSummary(updateWindow) })

  const query: GraduateQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['graduates', query],
    queryFn: () => fetchGraduates(query),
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

  const s = summary.data

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-ink">Graduates</h1>
          <p className="text-sm text-ink-soft">Former beneficiaries with a KH code, their studies and the follow-ups they need.</p>
        </div>
        <label className="sm:w-48">
          <span className="mb-1 block text-xs font-medium text-ink-soft">Update window</span>
          <Select
            value={updateWindow}
            onChange={(v) => setUpdateWindow(Number(v) as CoverageWindow)}
          >
            {coverageWindows.map((w) => (
              <option key={w} value={w}>
                Last {w} days
              </option>
            ))}
          </Select>
        </label>
      </div>

      {summary.isError && (
        <p role="alert" className="text-sm text-danger">Summary figures could not be loaded.</p>
      )}
      {s && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile
            label="Graduates"
            value={s.graduates}
            hint={s.archived > 0 ? `${s.archived} archived, not counted` : 'None archived'}
            icon={GraduationCap}
          />
          <StatTile label="Academic coverage" value={coverageValue(s.coverage)} hint={coverageHint(s.coverage)} icon={BookOpenCheck} />
          <StatTile label="Follow-ups" value={s.followUps} hint="Each with a reason and an owner" icon={Flag} />
          <StatTile label="Not in study" value={s.notInStudy} hint="Completed or not yet enrolled" icon={PauseCircle} />
        </div>
      )}

      <div className="flex items-start gap-2.5 rounded-lg bg-action/5 px-4 py-3.5 text-sm text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" />
        <p>
          Coverage counts graduates with an active or on-hold course whose latest update falls on or after{' '}
          {formatDate(windowStart(updateWindow))}. A graduate with two courses counts once. Contact and legal details are kept
          only where justified and are not shown here.
        </p>
      </div>

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search graduates"
          value={filters.search}
          placeholder="Search by name or KH code"
          onChange={(search) => updateFilters({ search })}
        />
        <FilterSelect
          label="Status"
          allLabel="All statuses"
          value={filters.status}
          options={graduateStatuses}
          onChange={(status) => updateFilters({ status })}
          className="md:w-40"
        />
        <FilterSelect
          label="Course state"
          allLabel="All course states"
          value={filters.enrolment}
          options={enrolmentStates}
          onChange={(enrolment) => updateFilters({ enrolment })}
          className="md:w-48"
        />
      </div>

      {isError ? (
        <p className="text-sm text-danger">Graduates could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columnsFor(windowStart(updateWindow))}
            rows={data?.rows ?? []}
            rowKey={(g) => g.id}
            loading={isPending}
            emptyMessage="No graduates match these filters."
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
            onPageSizeChange={(size) => {
              setPageSize(size)
              setPage(1)
            }}
            itemLabel="graduates"
          />
        </div>
      )}
    </div>
  )
}
