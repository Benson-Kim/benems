import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { AlarmClock, Hourglass, Info, MailOpen, UserX } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatusPill } from '@/components/ui/StatusPill'
import { StatTile } from '@/components/dashboard/StatTile'
import { BarList } from '@/components/dashboard/BarList'
import { countText } from '@/lib/counted'
import { formatDate } from '@/lib/dates'
import {
  communicationKinds,
  communicationKindStyles,
  communicationStatuses,
  communicationStatusStyles,
  fetchCommunications,
  fetchCommunicationSummary,
  getLiaisonNames,
  isOverdue,
  type CommunicationQuery,
  type LiaisonScope,
  type SchoolCommunicationRow,
} from '@/lib/schoolCommunications'

type Filters = Pick<CommunicationQuery, 'search' | 'status' | 'kind' | 'liaison'>

const defaultFilters: Filters = { search: '', status: 'all', kind: 'all', liaison: 'all' }

function FollowUpCell({ row }: { row: SchoolCommunicationRow }) {
  if (!row.followUp) return <span className="text-ink-soft">—</span>
  const { action, due } = row.followUp
  return (
    <div>
      <p className="text-ink">{action}</p>
      <p className={`text-xs tabular-nums ${isOverdue(row) ? 'font-medium text-danger' : 'text-ink-soft'}`}>
        {due ? `${isOverdue(row) ? 'Overdue since' : 'Due'} ${formatDate(due)}` : 'No due date'}
      </p>
    </div>
  )
}

const columns: Column<SchoolCommunicationRow>[] = [
  { header: 'Date', sortKey: 'date', accessor: (c) => <span className="whitespace-nowrap tabular-nums">{formatDate(c.on)}</span> },
  {
    header: 'School',
    sortKey: 'school',
    accessor: (c) => (
      <div>
        <p className="font-medium text-ink">{c.school}</p>
        <p className="text-xs text-ink-soft">{c.county}</p>
        <p className="text-xs text-ink-soft">Liaison: {c.liaison}</p>
      </div>
    ),
  },
  {
    header: 'Subject',
    sortKey: 'subject',
    accessor: (c) => (
      <div className="max-w-md">
        <p className="font-medium text-ink">{c.subject}</p>
        <p className="line-clamp-2 text-xs text-ink-soft">{c.summary}</p>
      </div>
    ),
  },
  { header: 'Kind', sortKey: 'kind', accessor: (c) => <StatusPill label={c.kind} tone={communicationKindStyles[c.kind]} /> },
  { header: 'Follow-up', sortKey: 'followUp', accessor: (c) => <FollowUpCell row={c} /> },
  { header: 'Status', sortKey: 'status', accessor: (c) => <StatusPill label={c.status} tone={communicationStatusStyles[c.status]} /> },
  {
    header: 'Last Edit',
    sortKey: 'lastEdit',
    accessor: (c) => (
      <div className="text-xs text-ink-soft">
        <p className="text-sm text-ink">{c.author}</p>
        <p className="whitespace-nowrap tabular-nums">
          {formatDate(c.editedOn)} · v{c.version}
        </p>
      </div>
    ),
  },
]

function LiaisonScopes({ scopes, unassigned }: { scopes: LiaisonScope[]; unassigned: string[] }) {
  return (
    <section className="rounded-xl border border-line bg-surface p-4">
      <h2 className="text-sm font-semibold text-ink">Assigned schools</h2>
      <p className="mt-1 text-sm text-ink-soft">Each liaison sees records for their assigned schools only.</p>
      <ul className="mt-4 space-y-3 text-sm">
        {scopes.map((s) => (
          <li key={s.liaison} className="flex flex-col gap-0.5 sm:flex-row sm:justify-between sm:gap-3">
            <span className="font-medium text-ink">{s.liaison}</span>
            <span className="text-ink-soft sm:text-right">{s.schools.join(', ')}</span>
          </li>
        ))}
        {unassigned.map((school) => (
          <li key={school} className="flex flex-col gap-0.5 sm:flex-row sm:justify-between sm:gap-3">
            <span className="font-medium text-warning">No liaison</span>
            <span className="text-ink-soft sm:text-right">{school}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

export function SchoolCommunications() {
  const [filters, setFilters] = useState<Filters>(defaultFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)

  const summary = useQuery({ queryKey: ['communication-summary'], queryFn: fetchCommunicationSummary })

  const query: CommunicationQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['school-communications', query],
    queryFn: () => fetchCommunications(query),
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
      <div>
        <h1 className="text-2xl font-bold text-ink">School communications</h1>
        <p className="text-sm text-ink-soft">Calls, visits and emails with partner schools, and the follow-ups they need.</p>
      </div>

      {summary.isError && (
        <p role="alert" className="text-sm text-danger">Summary figures could not be loaded.</p>
      )}
      {s && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile label="Open" value={s.open} hint="Waiting on KenyaHELP" icon={MailOpen} />
          <StatTile label="Waiting on school" value={s.waiting} hint="Reply or action due from the school" icon={Hourglass} />
          <StatTile
            label="Follow-ups overdue"
            value={s.followUpsOverdue}
            hint={s.followUpsUndated > 0 ? `${s.followUpsUndated} more with no due date` : 'Every open follow-up has a due date'}
            icon={AlarmClock}
          />
          <StatTile
            label="Schools without a liaison"
            value={s.unassignedSchools.length}
            hint={s.unassignedSchools.length > 0 ? s.unassignedSchools.join(', ') : 'Every school has a liaison'}
            icon={UserX}
          />
        </div>
      )}

      <div className="flex items-start gap-2.5 rounded-lg bg-action/5 px-4 py-3.5 text-sm text-ink-soft">
        <Info className="mt-0.5 size-4 shrink-0 text-action" />
        <p>
          This list is for reading only: records cannot be added or changed here. A note is a call, visit or meeting; sent mail
          is an email the liaison sent from their own account. Student names are not recorded.
        </p>
      </div>

      {s && (
        <div className="grid gap-4 lg:grid-cols-2">
          <BarList title={`Open and waiting by school, ${countText(s.activeTotal, 'record', 'records')}`} items={s.activeBySchool} total={s.activeTotal} />
          <LiaisonScopes scopes={s.scopes} unassigned={s.unassignedSchools} />
        </div>
      )}

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search communications"
          value={filters.search}
          placeholder="Search by school or subject"
          onChange={(search) => updateFilters({ search })}
        />
        <FilterSelect
          label="Status"
          allLabel="All statuses"
          value={filters.status}
          options={communicationStatuses}
          onChange={(status) => updateFilters({ status })}
          className="md:w-40"
        />
        <FilterSelect
          label="Kind"
          allLabel="All kinds"
          value={filters.kind}
          options={communicationKinds}
          onChange={(kind) => updateFilters({ kind })}
          className="md:w-40"
        />
        <FilterSelect
          label="Liaison"
          allLabel="All liaisons"
          value={filters.liaison}
          options={getLiaisonNames()}
          onChange={(liaison) => updateFilters({ liaison })}
          className="md:w-48"
        />
      </div>

      {isError ? (
        <p className="text-sm text-danger">Communications could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columns}
            rows={data?.rows ?? []}
            rowKey={(c) => c.id}
            loading={isPending}
            emptyMessage="No communications match these filters."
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
            itemLabel="records"
          />
        </div>
      )}
    </div>
  )
}
