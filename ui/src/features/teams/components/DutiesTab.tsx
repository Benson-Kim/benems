import { useState } from 'react'
import { Plus } from 'lucide-react'
import { date, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { RowAction } from '@/components/ui/RecordActions'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { emptyList } from '@/lib/records/emptyList'
import type { Duty } from '../api/types'
import { useDuties } from '../hooks/useDuties'
import { useTeamAccess } from '../hooks/useTeamAccess'
import { DUTY_PERIODS, DUTY_SCOPES, DUTY_TYPES, dutyLabels, dutyPeriods, dutyScopeLabels } from '../model/enums'
import { DUTY_WORDS, failureOf } from '../model/errors'
import { canChangeDuty, placeOf } from '../model/viewModels'
import { DutyFormDrawer } from './DutyFormDrawer'
import { DutyHandoverModal } from './DutyHandoverModal'
import { EventName } from './EventName'
import { LoadFailure, LoadMore, SavedNote } from './parts'

const columns: Column<Duty>[] = [
  { header: 'Member', accessor: (d) => <span className="font-medium">{d.member_name}</span> },
  { header: 'Duty', accessor: (d) => dutyLabels[d.duty] },
  {
    header: 'Scope',
    accessor: (d) => (d.scope_type === 'EVENT' && d.scope_id ? <EventName id={d.scope_id} name={placeOf(d)} /> : placeOf(d)),
  },
  { header: 'First day', accessor: (d) => date(d.from_date) },
  { header: 'Last day', accessor: (d) => (d.until_date ? date(d.until_date) : unknown('Open-ended')) },
  { header: 'Period', accessor: (d) => <StatusPill label={dutyPeriods[d.period].label} tone={dutyPeriods[d.period].tone} /> },
  { header: 'Handed over to', accessor: (d) => d.handover_to_member_name ?? unknown('None') },
]

export function DutiesTab() {
  const { canAddDuties } = useTeamAccess()
  const { filters, setFilters, list, rows } = useDuties()
  const [note, setNote] = useState<string | null>(null)
  const [editing, setEditing] = useState<Duty | 'new' | null>(null)
  const [handing, setHanding] = useState<Duty | null>(null)

  const actions: Column<Duty> = {
    header: 'Actions',
    accessor: (d) =>
      canChangeDuty(d) && (
        <div className="flex gap-1">
          <RowAction label="Edit" onClick={() => setEditing(d)} />
          <RowAction label="Hand over" onClick={() => setHanding(d)} />
        </div>
      ),
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 md:flex-row">
        <FilterSelect
          label="Duty"
          allLabel="All duties"
          value={filters.duty || 'all'}
          options={DUTY_TYPES}
          optionLabel={(type) => dutyLabels[type]}
          onChange={(duty) => setFilters({ duty: duty === 'all' ? '' : duty })}
          className="md:w-52"
        />
        <FilterSelect
          label="Scope"
          allLabel="All scopes"
          value={filters.scope || 'all'}
          options={DUTY_SCOPES}
          optionLabel={(scope) => dutyScopeLabels[scope]}
          onChange={(scope) => setFilters({ scope: scope === 'all' ? '' : scope })}
          className="md:w-52"
        />
        <FilterSelect
          label="Period"
          allLabel="Any time"
          value={filters.period || 'all'}
          options={DUTY_PERIODS}
          optionLabel={(period) => dutyPeriods[period].label}
          onChange={(period) => setFilters({ period: period === 'all' ? '' : period })}
          className="md:w-52"
        />
        {canAddDuties && (
          <Button variant="primary" className="md:ml-auto" onClick={() => setEditing('new')}>
            <Plus className="size-4" aria-hidden="true" />
            Add duty
          </Button>
        )}
      </div>
      <SavedNote message={note} />
      {list.isError ? (
        <LoadFailure message={failureOf(list.error, 'Duties could not be loaded. Try again shortly.', DUTY_WORDS).message} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table
            columns={rows.some(canChangeDuty) ? [...columns, actions] : columns}
            rows={rows}
            rowKey={(d) => d.id}
            loading={list.isPending}
            emptyMessage={emptyList('duties', filters)}
          />
          <LoadMore list={list} what="duties" />
        </>
      )}
      {editing && (
        <DutyFormDrawer
          key={editing === 'new' ? 'new' : editing.id}
          row={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={(saved) => {
            setEditing(null)
            setNote(`${saved.member_name}’s duty is saved.`)
          }}
        />
      )}
      {handing && (
        <DutyHandoverModal
          key={handing.id}
          duty={handing}
          onClose={() => setHanding(null)}
          onHandedOver={({ next_duty }) => {
            setHanding(null)
            setNote(`${dutyLabels[next_duty.duty]} is handed over to ${next_duty.member_name}.`)
          }}
        />
      )}
    </div>
  )
}
