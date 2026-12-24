import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Briefcase, CalendarOff, HeartHandshake, Plus, UserCheck } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatusPill } from '@/components/ui/StatusPill'
import { RecordsToggle } from '@/components/ui/RecordActions'
import { useTeamMemberCrud } from '@/components/ui/useTeamMemberCrud'
import { StatTile } from '@/components/dashboard/StatTile'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { stacked } from '@/components/programme/cells'
import { formatDate } from '@/lib/dates'
import {
  fetchVolunteers,
  fetchVolunteerSummary,
  volunteerRoles,
  volunteerStatuses,
  volunteerStatusStyles,
  type VolunteerQuery,
  type VolunteerRow,
} from '@/lib/volunteers'
import { Button } from '@/components/ui/Button'
import { canManageRoster } from '@/lib/teamAccess'
import { isServerApiMode } from '@/lib/apiMode'
import { useSignedInUser } from '@/lib/session'

type Filters = Pick<VolunteerQuery, 'search' | 'role' | 'status' | 'archived'>

const CASELOAD = 'Caseload'

const defaultFilters: Filters = { search: '', role: 'all', status: 'all', archived: false }
const defaultVolunteerRoles = ['Case Owner'] as const

const allColumns: Column<VolunteerRow>[] = [
  { header: 'Volunteer', sortKey: 'name', accessor: (v) => <BeneficiaryIdentity initials={v.initials} name={v.name} detail={v.id} /> },
  { header: 'Role', sortKey: 'role', accessor: (v) => stacked(v.roles.join(', '), v.county) },
  { header: CASELOAD, sortKey: 'caseload', accessor: (v) => <span className="tabular-nums">{v.caseload}</span>, align: 'right' },
  {
    header: 'Last Engagement',
    sortKey: 'lastEngagement',
    accessor: (v) =>
      v.lastEngagement ? (
        <span className="whitespace-nowrap tabular-nums">{formatDate(v.lastEngagement)}</span>
      ) : (
        <span className="text-ink-soft">None recorded</span>
      ),
  },
  {
    header: 'Status',
    sortKey: 'status',
    accessor: (v) =>
      stacked(
        <StatusPill label={v.status} tone={volunteerStatusStyles[v.status]} />,
        v.since && <span className="whitespace-nowrap tabular-nums">Since {formatDate(v.since)}</span>,
      ),
  },
]
// This browser holds only some of the server's beneficiaries, so counts of them would be wrong
const columns = isServerApiMode ? allColumns.filter((c) => c.header !== CASELOAD) : allColumns

export function Volunteers() {
  const user = useSignedInUser()
  const canManageTeam = canManageRoster(user)
  const [filters, setFilters] = useState<Filters>(defaultFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)
  const crud = useTeamMemberCrud<VolunteerRow>(filters.archived, defaultVolunteerRoles)

  const summary = useQuery({ queryKey: ['volunteer-summary'], queryFn: () => fetchVolunteerSummary() })

  const query: VolunteerQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['volunteers', query],
    queryFn: () => fetchVolunteers(query),
    placeholderData: (prev, prevQuery) => ((prevQuery?.queryKey[1] as VolunteerQuery | undefined)?.archived === query.archived ? prev : undefined),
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
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{filters.archived ? 'Archived volunteers' : 'Volunteers'}</h1>
          <p className="text-sm text-ink-soft">
            {filters.archived
              ? 'Restore a volunteer, or delete them for good.'
              : isServerApiMode
                ? 'Case owners, mentors and tutors.'
                : 'Case owners, mentors and tutors, with their current caseload.'}
          </p>
        </div>
        {canManageTeam && (
          <Button variant="primary" disabled={crud.busy} onClick={crud.add}>
            <Plus className="size-4" aria-hidden="true" />
            Add volunteer
          </Button>
        )}
      </div>

      {summary.isError && (
        <p role="alert" className="text-sm text-danger">Summary figures could not be loaded.</p>
      )}
      {summary.data && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile
            label="Active volunteers"
            value={summary.data.active}
            hint={`${summary.data.total} on the roster`}
            icon={HeartHandshake}
          />
          {!isServerApiMode && <StatTile label="Case owners" value={summary.data.caseOwners} hint="Active, holding a caseload" icon={UserCheck} />}
          {!isServerApiMode && (
            <StatTile
              label="Average caseload"
              value={summary.data.averageCaseload}
              hint="Beneficiaries per case owner"
              icon={Briefcase}
            />
          )}
          <StatTile label="On leave" value={summary.data.onLeave} hint="Not taking new cases" icon={CalendarOff} />
        </div>
      )}

      <RecordsToggle archived={filters.archived} onChange={(archived) => updateFilters({ archived })} />

      {crud.notice}

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search volunteers"
          value={filters.search}
          placeholder="Search by name or county"
          onChange={(search) => updateFilters({ search })}
        />
        <FilterSelect
          label="Role"
          allLabel="All roles"
          value={filters.role}
          options={volunteerRoles}
          onChange={(role) => updateFilters({ role })}
          className="md:w-52"
        />
        <FilterSelect
          label="Status"
          allLabel="All statuses"
          value={filters.status}
          options={volunteerStatuses}
          onChange={(status) => updateFilters({ status })}
          className="md:w-52"
        />
      </div>

      {isError ? (
        <p className="text-sm text-danger">Volunteers could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={canManageTeam ? [...columns, crud.column] : columns}
            rows={data?.rows ?? []}
            rowKey={(v) => v.id}
            loading={isPending}
            emptyMessage={filters.archived ? 'No archived volunteers match these filters.' : 'No volunteers match these filters.'}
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
            itemLabel="volunteers"
          />
        </div>
      )}

      {crud.overlays}
    </div>
  )
}
