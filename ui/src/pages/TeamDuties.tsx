import { useState } from 'react'
import { Link } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { AlarmClock, BadgeCheck, ListTodo, Plus, UsersRound } from 'lucide-react'
import { Table, type Column } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { StatusPill } from '@/components/ui/StatusPill'
import { Tabs } from '@/components/ui/Tabs'
import { ModalButton } from '@/components/ui/Modal'
import { RecordsToggle } from '@/components/ui/RecordActions'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { useTeamMemberCrud } from '@/components/ui/useTeamMemberCrud'
import { StatTile } from '@/components/dashboard/StatTile'
import { count, date, pill, unknown } from '@/components/programme/cells'
import { formatDate } from '@/lib/dates'
import { label, memberName } from '@/lib/missions'
import { findTask, type StoredTask } from '@/lib/tasks'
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

const eventCell = (event: LinkedEvent | null, fallback: string) =>
  event ? (
    <Link to={event.href} className="font-medium text-action hover:underline">
      {event.title}
    </Link>
  ) : (
    unknown(fallback)
  )

const memberColumns: Column<MemberRow>[] = [
  { header: 'Member', accessor: (m) => <span className="font-medium">{m.name}</span> },
  { header: 'Graduate link', accessor: (m) => m.graduateId ?? unknown('No graduate link') },
  { header: 'Login', accessor: (m) => (m.hasLogin ? 'Staff account' : unknown('No login')) },
  { header: 'Current duties', accessor: (m) => count(m.duties), align: 'right' },
  { header: 'Open tasks', accessor: (m) => count(m.openTasks), align: 'right' },
  {
    header: 'Status',
    accessor: (m) =>
      m.active ? 'Active' : unknown(m.activeUntil ? `Inactive since ${formatDate(m.activeUntil)}` : 'Inactive'),
  },
]

const dutyColumns: Column<DutyRow>[] = [
  { header: 'Member', accessor: (d) => <span className="font-medium">{memberName(d.memberId)}</span> },
  { header: 'Duty', accessor: (d) => label(d.duty) },
  { header: 'Scope', accessor: (d) => eventCell(d.event, d.scope) },
  { header: 'From', accessor: (d) => date(d.from) },
  { header: 'Until', accessor: (d) => (d.until ? formatDate(d.until) : unknown('Open-ended')) },
  { header: 'Handed over to', accessor: (d) => (d.handoverToId ? memberName(d.handoverToId) : unknown('None')) },
]

const taskColumns: Column<TaskRow>[] = [
  {
    header: 'Task',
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
    accessor: (t) => (
      <div>
        <p className="font-medium">{memberName(t.ownerId)}</p>
        {t.collaborators > 0 && <p className="text-xs text-ink-soft">+{t.collaborators} helping</p>}
      </div>
    ),
  },
  { header: 'Linked to', accessor: (t) => (t.graduateId ? `Graduate ${t.graduateId}` : eventCell(t.event, 'No link')) },
  {
    header: 'Due',
    accessor: (t) => (
      <div className="flex flex-wrap items-center gap-2">
        {t.due ? formatDate(t.due) : unknown('No due date')}
        {t.overdue && <StatusPill label="Overdue" tone="bg-danger/10 text-danger" />}
      </div>
    ),
  },
  { header: 'State', accessor: (t) => pill(t.state) },
]

function TaskList() {
  const [search, setSearch] = useState('')
  const [owner, setOwner] = useState<TaskQuery['owner']>('all')
  const [state, setState] = useState<TaskQuery['state']>('all')
  const [editing, setEditing] = useState<StoredTask | 'new' | null>(null)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)

  const query: TaskQuery = { search, owner, state, page, pageSize }
  const { data, isPending, isError } = useQuery({
    queryKey: ['tasks', query],
    queryFn: () => fetchTasks(query),
    placeholderData: keepPreviousData,
  })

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
        <ModalButton variant="primary" className="inline-flex items-center gap-2 md:ml-auto" onClick={() => setEditing('new')}>
          <Plus className="size-4" aria-hidden="true" />
          Add task
        </ModalButton>
      </div>
      {isError ? (
        <p className="text-sm text-danger">Tasks could not be loaded. Try again shortly.</p>
      ) : (
        <>
          <Table
            columns={taskColumns}
            onRowClick={(t) => setEditing(findTask(t.id))}
            rows={data?.rows ?? []}
            rowKey={(t) => t.id}
            loading={isPending}
            emptyMessage="No tasks match these filters."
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

export function TeamDuties() {
  const [view, setView] = useState<View>('members')
  const [archived, setArchived] = useState(false)
  const crud = useTeamMemberCrud<MemberRow>(archived)
  const { data, isPending, isError } = useQuery({ queryKey: ['team'], queryFn: () => fetchTeam() })
  const summary = data?.summary
  const members = usePagedRows((archived ? data?.archivedMembers : data?.members) ?? [], 'team members')
  const duties = usePagedRows(data?.duties ?? [], 'duties')

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">Team and duties</h1>
          <p className="text-sm text-ink-soft">Adults on the team, the duties they hold and the tasks they own.</p>
        </div>
        <ModalButton variant="primary" className="inline-flex items-center gap-2" onClick={crud.add}>
          <Plus className="size-4" aria-hidden="true" />
          Add team member
        </ModalButton>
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

      <Tabs
        items={[
          { value: 'members', label: 'Members', count: data?.members.length },
          { value: 'duties', label: 'Duties', count: data?.duties.length },
          { value: 'tasks', label: 'Tasks', count: summary?.allTasks },
        ]}
        value={view}
        onChange={(next) => setView(next as View)}
      />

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
          {crud.notice}
          <Table
            columns={[...memberColumns, crud.column]}
            rows={members.rows}
            rowKey={(m) => m.id}
            loading={isPending}
            emptyMessage={archived ? 'No archived team members.' : 'No team members yet.'}
          />
          {members.pagination}
        </div>
      ) : (
        <div className="space-y-4">
          <Table columns={dutyColumns} rows={duties.rows} rowKey={(d) => d.id} loading={isPending} />
          {duties.pagination}
        </div>
      )}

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
