import type { ReactNode } from 'react'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { RecordsToggle } from '@/components/ui/RecordActions'
import { SearchInput } from '@/components/ui/SearchInput'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { count, stacked, unknown } from '@/components/programme/cells'
import { formatDate } from '@/lib/dates'
import { initialsOf } from '@/lib/teamMembers'
import { emptyList } from '@/lib/records/emptyList'
import type { MemberFilters, TeamMember } from '../api/types'
import type { useTeamMembers } from '../hooks/useTeamMembers'
import { MEMBER_STATUSES, memberStatusTones, VOLUNTEER_ROLES, type MemberSort } from '../model/enums'
import { failureOf, MEMBER_WORDS } from '../model/errors'
import { MAX_SEARCH } from '../model/filters'
import { LoadFailure, LoadMore } from './parts'
import type { useMemberActions } from './useMemberActions'

const statusDetail = (m: TeamMember) => {
  if (m.archived_at) return `Archived ${formatDate(m.archived_at)}`
  if (m.active_until) return `${m.status === 'Inactive' ? 'Left' : 'Active until'} ${formatDate(m.active_until)}`
  return m.since && `Since ${formatDate(m.since)}`
}

const columns: Column<TeamMember>[] = [
  {
    header: 'Member',
    sortKey: 'name',
    accessor: (m) => <BeneficiaryIdentity initials={initialsOf(m.name)} name={m.name} detail={m.county || 'No county'} />,
  },
  { header: 'Volunteer roles', accessor: (m) => (m.volunteer_roles.length ? m.volunteer_roles.join(', ') : unknown('None')) },
  { header: 'Login', accessor: (m) => (m.has_login ? 'Linked' : unknown('None')) },
  { header: 'Current duties', align: 'right', accessor: (m) => count(m.current_duties) },
  { header: 'Open tasks', align: 'right', accessor: (m) => count(m.open_tasks) },
  { header: 'Status', accessor: (m) => stacked(<StatusPill label={m.status} tone={memberStatusTones[m.status]} />, statusDetail(m)) },
]

const sortStateOf = (sort: MemberSort): SortState | null => {
  if (sort === '-created_at') return null
  return { key: 'name', dir: sort === 'name' ? 'asc' : 'desc' }
}

interface Props {
  /** What the rows are called, for the search and the empty list. */
  what: 'team members' | 'volunteers'
  source: ReturnType<typeof useTeamMembers>
  actions: ReturnType<typeof useMemberActions>
  children?: ReactNode
}

export function MemberList({ what, source, actions, children }: Readonly<Props>) {
  const { filters, setFilters, list, rows } = source
  const set = (change: Partial<MemberFilters>) => setFilters(change)
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* An archived member has no status of their own to filter by. */}
        <RecordsToggle archived={filters.archived} onChange={(archived) => set({ archived, status: '' })} />
        {children}
      </div>
      {actions.note}
      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput label={`Search ${what}`} value={filters.search} placeholder="Search by name or county" maxLength={MAX_SEARCH} onChange={(search) => set({ search })} />
        <FilterSelect
          label="Volunteer role"
          allLabel="All volunteer roles"
          value={filters.role || 'all'}
          options={VOLUNTEER_ROLES}
          onChange={(role) => set({ role: role === 'all' ? '' : role })}
          className="md:w-52"
        />
        {!filters.archived && (
          <FilterSelect
            label="Status"
            allLabel="All statuses"
            value={filters.status || 'all'}
            options={MEMBER_STATUSES}
            onChange={(status) => set({ status: status === 'all' ? '' : status })}
            className="md:w-52"
          />
        )}
      </div>
      {list.isError ? (
        <LoadFailure
          message={failureOf(list.error, `The ${what} could not be loaded. Try again shortly.`, MEMBER_WORDS).message}
          retry={list.refetch}
          busy={list.isFetching}
        />
      ) : (
        <>
          <Table
            columns={[...columns, ...actions.columns]}
            rows={rows}
            rowKey={(m) => m.id}
            rowMenu={actions.rowMenu}
            loading={list.isPending}
            emptyMessage={emptyList(what, filters)}
            sort={sortStateOf(filters.sort)}
            onSortChange={(next) => set({ sort: next?.dir === 'desc' ? '-name' : 'name' })}
          />
          <LoadMore list={list} what={what} />
        </>
      )}
      {actions.overlays}
    </div>
  )
}
