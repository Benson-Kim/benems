import { useState } from 'react'
import { Plus } from 'lucide-react'
import { stacked, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { RecordsToggle } from '@/components/ui/RecordActions'
import { SearchInput } from '@/components/ui/SearchInput'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { Switch } from '@/components/ui/Toggles'
import { formatDate } from '@/lib/dates'
import { emptyList } from '@/lib/records/emptyList'
import type { Task } from '../api/types'
import { useMemberChoices } from '../hooks/useChoices'
import { useMyTeamMember } from '../hooks/useMyTeamMember'
import { useTasks } from '../hooks/useTasks'
import { useTeamAccess } from '../hooks/useTeamAccess'
import { TASK_SHOWS, TASK_SORTS, taskShowLabel, taskSortLabels, taskStates, type TaskSort } from '../model/enums'
import { failureOf, TASK_WORDS } from '../model/errors'
import { MAX_SEARCH } from '../model/filters'
import { linkedTo } from '../model/viewModels'
import { EventName } from './EventName'
import { LoadFailure, LoadMore, LoadOnUse, SavedNote } from './parts'
import { TaskCreateDrawer } from './TaskCreateDrawer'
import { TaskDetailDrawer } from './TaskDetailDrawer'

const columns: Column<Task>[] = [
  {
    header: 'Task',
    accessor: (t) => stacked(<span className="font-semibold">{t.title}</span>, [t.description, t.required_for_event && 'Required for the event'].filter(Boolean).join(' · ')),
  },
  {
    header: 'Owner',
    accessor: (t) => stacked(<span className="font-medium">{t.owner_name}</span>, t.collaborators.length > 0 && `+${t.collaborators.length} helping`),
  },
  {
    header: 'Linked to',
    accessor: (t) => (t.event_id && t.event_name ? stacked(<EventName id={t.event_id} name={t.event_name} />, t.session_name) : (linkedTo(t) ?? unknown('No link'))),
  },
  {
    header: 'Due',
    accessor: (t) => (
      <div className="flex flex-wrap items-center gap-2">
        {t.due_date ? <span className="whitespace-nowrap tabular-nums">{formatDate(t.due_date)}</span> : unknown('No due date')}
        {t.is_overdue && <StatusPill label="Overdue" tone="bg-danger/10 text-danger" />}
      </div>
    ),
  },
  { header: 'State', accessor: (t) => <StatusPill label={taskStates[t.state].label} tone={taskStates[t.state].tone} /> },
]

export function TasksTab() {
  const { canAddTasks } = useTeamAccess()
  const { data: me } = useMyTeamMember()
  const owners = useMemberChoices()
  const { filters, setFilters, list, rows } = useTasks()
  const [note, setNote] = useState<string | null>(null)
  const [isAdding, setIsAdding] = useState(false)
  const [opened, setOpened] = useState<Task | null>(null)
  const ownerNames = new Map([...rows.map((t) => [t.owner_id, t.owner_name] as const), ...owners.members.map((m) => [m.id, m.name] as const)])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-4">
        <RecordsToggle archived={filters.archived} onChange={(archived) => setFilters({ archived })} />
        {(me || filters.mine) && <Switch label="My tasks only" checked={filters.mine} onChange={(e) => setFilters({ mine: e.target.checked })} />}
        {canAddTasks && (
          <Button variant="primary" className="ml-auto" onClick={() => setIsAdding(true)}>
            <Plus className="size-4" aria-hidden="true" />
            Add task
          </Button>
        )}
      </div>
      <div className="flex flex-col gap-3 md:flex-row md:flex-wrap">
        <div className="md:min-w-72 md:flex-1">
          <SearchInput label="Search tasks" value={filters.search} placeholder="Search by title or description" maxLength={MAX_SEARCH} onChange={(search) => setFilters({ search })} />
        </div>
        <LoadOnUse load={owners.load} className="md:w-48">
          <FilterSelect
            label="Owner"
            allLabel="All owners"
            value={filters.owner || 'all'}
            options={[...ownerNames.keys()]}
            optionLabel={(id) => ownerNames.get(id) ?? 'Chosen owner'}
            onChange={(owner) => setFilters({ owner: owner === 'all' ? '' : owner })}
            className="block"
          />
        </LoadOnUse>
        <FilterSelect
          label="State"
          allLabel="All states"
          value={filters.show || 'all'}
          options={TASK_SHOWS}
          optionLabel={taskShowLabel}
          onChange={(show) => setFilters({ show: show === 'all' ? '' : show })}
          className="md:w-40"
        />
        <div className="md:w-44">
          <Select aria-label="Order" value={filters.sort} onChange={(sort) => setFilters({ sort: sort as TaskSort })}>
            {TASK_SORTS.map((sort) => (
              <option key={sort} value={sort}>
                {taskSortLabels[sort]}
              </option>
            ))}
          </Select>
        </div>
      </div>
      <SavedNote message={note} />
      {list.isError ? (
        <LoadFailure message={failureOf(list.error, 'Tasks could not be loaded. Try again shortly.', TASK_WORDS).message} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table
            columns={columns}
            rows={rows}
            rowKey={(t) => t.id}
            onRowClick={(t) => {
              setNote(null)
              setOpened(t)
            }}
            loading={list.isPending}
            emptyMessage={emptyList('tasks', filters)}
          />
          <LoadMore list={list} what="tasks" />
        </>
      )}
      {isAdding && (
        <TaskCreateDrawer
          onClose={() => setIsAdding(false)}
          onSaved={(saved) => {
            setIsAdding(false)
            setNote(`“${saved.title}” is added for ${saved.owner_name}.`)
          }}
        />
      )}
      {opened && <TaskDetailDrawer key={opened.id} row={opened} onClose={() => setOpened(null)} />}
    </div>
  )
}
