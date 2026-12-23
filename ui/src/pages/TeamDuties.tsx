import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { AlarmClock, BadgeCheck, ListTodo, Plus, UsersRound } from 'lucide-react'
import { canAccessSection } from '@/lib/permissions'
import { canCreateTasks, canManageRoster, canManageTask } from '@/lib/teamAccess'
import { useSignedInUser } from '@/lib/session'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { StatusPill } from '@/components/ui/StatusPill'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
import { RecordsToggle } from '@/components/ui/RecordActions'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { useTeamMemberCrud } from '@/components/ui/useTeamMemberCrud'
import { StatTile } from '@/components/dashboard/StatTile'
import { count, date, pill, unknown } from '@/components/programme/cells'
import { formatDate } from '@/lib/dates'
import { label, memberName } from '@/lib/missions'
import { useTeamMembers } from '@/lib/teamMembers'
import { findTask, taskEventChoices, type StoredTask } from '@/lib/tasks'
import { TaskFormPanel } from '@/components/team/TaskFormPanel'
import {
  fetchTasks,
  fetchTeam,
  taskOwners,
  taskStates,
  type DutyRow,
  type LinkedEvent,
  type MemberRow,
  type TaskQuery,
  type TaskRow,
} from '@/lib/team'
import { Button } from '@/components/ui/Button'

const eventCell = (event: LinkedEvent | null, fallback: string, canViewEvents: boolean) =>
  event ? (
    canViewEvents ? (
      <Link to={event.href} className="font-medium text-action hover:underline">
        {event.title}
      </Link>
    ) : (
      <span className="font-medium text-ink">{event.title}</span>
    )
  ) : (
    unknown(fallback)
  )

const memberColumns: Column<MemberRow>[] = [
  { header: 'Member', accessor: (m) => <span className="font-medium">{m.name}</span>, sortValue: (m) => m.name },
  { header: 'Graduate link', accessor: (m) => m.graduateId ?? unknown('No graduate link'), sortValue: (m) => m.graduateId },
  { header: 'Login', accessor: (m) => (m.hasLogin ? 'Staff account' : unknown('No login')), sortValue: (m) => (m.hasLogin ? 'Staff account' : null) },
  { header: 'Current duties', accessor: (m) => count(m.duties), align: 'right', sortValue: (m) => m.duties },
  { header: 'Open tasks', accessor: (m) => count(m.openTasks), align: 'right', sortValue: (m) => m.openTasks },
  {
    header: 'Status',
    sortValue: (m) => (m.active ? 'Active' : 'Inactive'),
    accessor: (m) =>
      m.active ? 'Active' : unknown(m.activeUntil ? `Inactive since ${formatDate(m.activeUntil)}` : 'Inactive'),
  },
]

const makeDutyColumns = (canViewEvents: boolean): Column<DutyRow>[] => [
  { header: 'Member', accessor: (d) => <span className="font-medium">{memberName(d.memberId)}</span>, sortValue: (d) => memberName(d.memberId) },
  { header: 'Duty', accessor: (d) => label(d.duty), sortValue: (d) => label(d.duty) },
  { header: 'Scope', accessor: (d) => eventCell(d.event, d.scope, canViewEvents), sortValue: (d) => d.scope },
  { header: 'From', accessor: (d) => date(d.from), sortValue: (d) => d.from },
  { header: 'Until', accessor: (d) => (d.until ? formatDate(d.until) : unknown('Open-ended')), sortValue: (d) => d.until },
  {
    header: 'Handed over to',
    accessor: (d) => (d.handoverToId ? memberName(d.handoverToId) : unknown('None')),
    sortValue: (d) => (d.handoverToId ? memberName(d.handoverToId) : null),
  },
]

const makeTaskColumns = (canViewEvents: boolean): Column<TaskRow>[] => [
  {
    header: 'Task',
    sortKey: 'title',
    accessor: (t) => (
      <div>
        <p className="font-semibold text-ink">{t.title}</p>
        <p className="text-xs text-ink-soft">
          {t.description}
          {t.requiredForEvent && ' · Required for the event'}
        </p>
      </div>
    ),
  },
  {
    header: 'Owner',
    sortKey: 'owner',
    accessor: (t) => (
      <div>
        <p className="font-medium">{memberName(t.ownerId)}</p>
        {t.collaborators > 0 && <p className="text-xs text-ink-soft">+{t.collaborators} helping</p>}
      </div>
    ),
  },
  { header: 'Linked to', sortKey: 'linkedTo', accessor: (t) => (t.graduateId ? `Graduate ${t.graduateId}` : eventCell(t.event, 'No link', canViewEvents)) },
  {
    header: 'Due',
    sortKey: 'due',
    accessor: (t) => (
      <div className="flex flex-wrap items-center gap-2">
        {t.due ? formatDate(t.due) : unknown('No due date')}
        {t.overdue && <StatusPill label="Overdue" tone="bg-danger/10 text-danger" />}
      </div>
    ),
  },
  { header: 'State', sortKey: 'state', accessor: (t) => pill(t.state) },
]

function TaskList() {
  const [search, setSearch] = useState('')
  const [owner, setOwner] = useState<TaskQuery['owner']>('all')
  const [state, setState] = useState<TaskQuery['state']>('all')
  const [editing, setEditing] = useState<StoredTask | 'new' | null>(null)
  const taskUser = useSignedInUser()
  const canAddTask = canCreateTasks(taskUser, taskEventChoices())
  const canViewEvents = canAccessSection(taskUser, 'Events')
  const taskColumns = makeTaskColumns(canViewEvents)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)

  const query: TaskQuery = { search, owner, state, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['tasks', query],
    queryFn: () => fetchTasks(query),
    placeholderData: keepPreviousData,
  })

  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize))
  if (data && !isPlaceholderData && page > lastPage) {
    setPage(lastPage)
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search tasks"
          value={search}
          placeholder="Search by title or description"
          onChange={(next) => {
            setSearch(next)
            setPage(1)
          }}
        />
        <FilterSelect
          label="Owner"
          allLabel="All owners"
          value={owner}
          options={taskOwners()}
          optionLabel={memberName}
          onChange={(next) => {
            setOwner(next)
            setPage(1)
          }}
          className="md:w-52"
        />
        <FilterSelect
          label="State"
          allLabel="All states"
          value={state}
          options={taskStates}
          optionLabel={label}
          onChange={(next) => {
            setState(next)
            setPage(1)
          }}
          className="md:w-52"
        />
        {canAddTask && (
          <Button variant="primary" className="md:ml-auto" onClick={() => setEditing('new')}>
            <Plus className="size-4" aria-hidden="true" />
            Add task
          </Button>
        )}
      </div>
      {isError ? (
        <p className="text-sm text-danger">Tasks could not be loaded. Try again shortly.</p>
      ) : (
        <>
          <Table
            columns={taskColumns}
            onRowClick={(t) => {
              const found = findTask(t.id)
              if (found && (canManageTask(taskUser, found.eventId) || found.ownerId === taskUser.memberId || found.collaboratorIds.includes(taskUser.memberId))) {
                setEditing(found)
              }
            }}
            rows={data?.rows ?? []}
            rowKey={(t) => t.id}
            loading={isPending}
            emptyMessage="No tasks match these filters."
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
            itemLabel="tasks"
          />
        </>
      )}
      {editing && (
        <TaskFormPanel
          key={editing === 'new' ? 'new' : editing.id}
          task={editing === 'new' ? undefined : editing}
          onClose={() => setEditing(null)}
          onSaved={() => setEditing(null)}
        />
      )}
    </div>
  )
}

type View = 'members' | 'duties' | 'tasks'

const emptyMembers: MemberRow[] = []
const emptyDuties: DutyRow[] = []
const dutyColumnsWithEvents = makeDutyColumns(true)
const dutyColumnsWithoutEvents = makeDutyColumns(false)

export function TeamDuties() {
  useTeamMembers()
  const tabsId = useId()
  const user = useSignedInUser()
  const canManageTeam = canManageRoster(user)
  const canViewEvents = canAccessSection(user, 'Events')
  const dutyColumns = canViewEvents ? dutyColumnsWithEvents : dutyColumnsWithoutEvents
  const [view, setView] = useState<View>('members')
  const [archived, setArchived] = useState(false)
  const crud = useTeamMemberCrud<MemberRow>(archived)
  const { data, isPending, isError } = useQuery({ queryKey: ['team'], queryFn: () => fetchTeam() })
  const summary = data?.summary
  const members = usePagedRows((archived ? data?.archivedMembers : data?.members) ?? emptyMembers, 'team members', memberColumns)
  const duties = usePagedRows(data?.duties ?? emptyDuties, 'duties', dutyColumns)

  const tabs = [
    { value: 'members', label: 'Members', count: data?.members.length },
    { value: 'duties', label: 'Duties', count: data?.duties.length },
    { value: 'tasks', label: 'Tasks', count: summary?.allTasks },
  ]

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">Team and duties</h1>
          <p className="text-sm text-ink-soft">Adults on the team, the duties they hold and the tasks they own.</p>
        </div>
        {canManageTeam && (
          <Button variant="primary" disabled={crud.busy} onClick={crud.add}>
            <Plus className="size-4" aria-hidden="true" />
            Add team member
          </Button>
        )}
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile
          label="Active members"
          value={summary?.activeMembers ?? '—'}
          hint={summary ? `${summary.withoutLogin} with no login` : 'Members with no end date'}
          icon={UsersRound}
        />
        <StatTile label="Current duties" value={summary?.currentDuties ?? '—'} hint="Organisation, school or event scope" icon={BadgeCheck} />
        <StatTile label="Open tasks" value={summary?.openTasks ?? '—'} hint="To do, in progress or blocked" icon={ListTodo} />
        <StatTile label="Overdue" value={summary?.overdueTasks ?? '—'} hint="A task with no due date is never overdue" icon={AlarmClock} />
      </div>

      {crud.notice}

      <Tabs id={tabsId} aria-label="Team sections" items={tabs} value={view} onChange={(next) => setView(next as View)} />

      <TabPanel id={tabsId} items={tabs} value={view}>
        {view === 'tasks' ? (
          <TaskList />
        ) : isError ? (
          <p className="text-sm text-danger">The team could not be loaded. Try again shortly.</p>
        ) : view === 'members' ? (
          <div className="space-y-4">
            <RecordsToggle
              archived={archived}
              onChange={(next) => {
                setArchived(next)
                members.firstPage()
              }}
            />
            <Table
              columns={canManageTeam ? [...memberColumns, crud.column] : memberColumns}
              rows={members.rows}
              {...members.sortProps}
              rowKey={(m) => m.id}
              loading={isPending}
              emptyMessage={archived ? 'No archived team members.' : 'No team members yet.'}
            />
            {members.pagination}
          </div>
        ) : (
          <div className="space-y-4">
            <Table columns={dutyColumns} rows={duties.rows} {...duties.sortProps} rowKey={(d) => d.id} loading={isPending} />
            {duties.pagination}
          </div>
        )}
      </TabPanel>

      {crud.overlays}

      <InfoPanel title="A duty grants no access">
        <p>
          Duties and tasks record who is responsible. They never create a login or open any record. Access comes only from
          an approved account role in Users &amp; Roles, and a team member may have no login at all.
        </p>
      </InfoPanel>
    </div>
  )
}
