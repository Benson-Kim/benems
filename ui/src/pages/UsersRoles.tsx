import { useId, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { MailPlus, ShieldAlert, ShieldCheck, UserCheck } from 'lucide-react'
import { DemoFigures } from '@/components/ui/DemoFigures'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatusPill } from '@/components/ui/StatusPill'
import { StatTile } from '@/components/dashboard/StatTile'
import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { countText } from '@/lib/counted'
import { formatDate } from '@/lib/dates'
import {
  fetchRoles,
  fetchUsers,
  fetchUserSummary,
  userRoles,
  userStatuses,
  userStatusStyles,
  type UserQuery,
  type UserRow,
} from '@/lib/users'

type Filters = Pick<UserQuery, 'search' | 'role' | 'status'>

const defaultFilters: Filters = { search: '', role: 'all', status: 'all' }

const columns: Column<UserRow>[] = [
  { header: 'User', sortKey: 'name', accessor: (u) => <BeneficiaryIdentity initials={u.initials} name={u.name} detail={u.id} /> },
  { header: 'Role', sortKey: 'role', accessor: (u) => u.role },
  {
    header: 'Last Sign-in',
    sortKey: 'lastSignIn',
    accessor: (u) =>
      u.lastSignIn ? (
        <span className="whitespace-nowrap tabular-nums">{formatDate(u.lastSignIn)}</span>
      ) : (
        <span className="text-ink-soft">Never</span>
      ),
  },
  {
    header: 'Two-step',
    sortKey: 'twoStep',
    accessor: (u) =>
      u.twoStep ? (
        <StatusPill label="On" tone="bg-success/10 text-success" />
      ) : (
        <StatusPill label="Off" tone="bg-warning/10 text-warning" />
      ),
  },
  { header: 'Status', sortKey: 'status', accessor: (u) => <StatusPill label={u.status} tone={userStatusStyles[u.status]} /> },
]

const accessLink = 'font-medium text-action hover:underline'

export function UsersRoles() {
  return (
    <DemoFigures
      title="Users & Roles"
      instead={
        <p>
          See who holds which role under{' '}
          <Link to="/access?tab=grants" className={accessLink}>
            Grants
          </Link>
          , and who has been invited under{' '}
          <Link to="/access?tab=invitations" className={accessLink}>
            Invitations
          </Link>
          .
        </p>
      }
    >
      <SampleUsers />
    </DemoFigures>
  )
}

function SampleUsers() {
  const rolesHeadingId = useId()
  const [filters, setFilters] = useState<Filters>(defaultFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)

  const summary = useQuery({ queryKey: ['user-summary'], queryFn: fetchUserSummary })
  const roles = useQuery({ queryKey: ['roles'], queryFn: fetchRoles })

  const query: UserQuery = { ...filters, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['users', query],
    queryFn: () => fetchUsers(query),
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
        <h1 className="text-2xl font-bold text-ink">Users &amp; Roles</h1>
        <p className="text-sm text-ink-soft">Who can sign in to BeneMS, and what each role allows.</p>
      </div>

      {summary.isError && (
        <p role="alert" className="text-sm text-danger">Summary figures could not be loaded.</p>
      )}
      {summary.data && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile
            label="Active users"
            value={summary.data.active}
            hint={countText(summary.data.total, 'account', 'accounts')}
            icon={UserCheck}
          />
          <StatTile label="Access administrators" value={summary.data.administrators} hint="Invite, disable and carry out grants" icon={ShieldCheck} />
          <StatTile label="Pending invites" value={summary.data.invited} hint="Not signed in yet" icon={MailPlus} />
          <StatTile
            label="Without two-step sign-in"
            value={summary.data.withoutTwoStep}
            hint="Active users to follow up"
            icon={ShieldAlert}
          />
        </div>
      )}

      {roles.isError && (
        <p role="alert" className="text-sm text-danger">Role definitions could not be loaded.</p>
      )}
      {roles.data && (
        <section aria-labelledby={rolesHeadingId} className="space-y-3">
          <h2 id={rolesHeadingId} className="text-sm font-semibold text-ink">
            Roles
          </h2>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
            {roles.data.map((r) => {
              const selected = filters.role === r.name
              return (
                <button
                  key={r.name}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => updateFilters({ role: selected ? 'all' : r.name })}
                  className={`rounded-xl border bg-surface p-4 text-left hover:bg-surface-muted ${selected ? 'border-action' : 'border-line'}`}
                >
                  <p className="text-sm font-semibold text-ink">{r.name}</p>
                  <p className="mt-1 text-xs text-ink-soft">{r.description}</p>
                  <p className="mt-3 text-xs font-medium tabular-nums text-ink">
                    {r.users} {r.users === 1 ? 'user' : 'users'}
                  </p>
                </button>
              )
            })}
          </div>
        </section>
      )}

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search users"
          value={filters.search}
          placeholder="Search by name or user ID"
          onChange={(search) => updateFilters({ search })}
        />
        <FilterSelect
          label="Role"
          allLabel="All roles"
          value={filters.role}
          options={userRoles}
          onChange={(role) => updateFilters({ role })}
          className="md:w-52"
        />
        <FilterSelect
          label="Status"
          allLabel="All statuses"
          value={filters.status}
          options={userStatuses}
          onChange={(status) => updateFilters({ status })}
          className="md:w-52"
        />
      </div>

      {isError ? (
        <p className="text-sm text-danger">Users could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columns}
            rows={data?.rows ?? []}
            rowKey={(u) => u.id}
            loading={isPending}
            emptyMessage="No users match these filters."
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
            itemLabel="users"
          />
        </div>
      )}
    </div>
  )
}
