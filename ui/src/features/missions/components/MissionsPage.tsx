import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Plus } from 'lucide-react'
import { date, stacked, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { RecordsToggle } from '@/components/ui/RecordActions'
import { SearchInput } from '@/components/ui/SearchInput'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { MAX_SEARCH } from '@/lib/records/linkFilters'
import type { MissionSummary } from '../api/types'
import { useMissions } from '../hooks/queries'
import { useMissionsAccess } from '../hooks/useMissionsAccess'
import { EVENT_PHASES, label, phaseTone } from '../model/enums'
import { loadFailure, TRIP_WORDS } from '../model/errors'
import { hrefOf } from '../model/viewModels'
import { MissionFormDrawer } from './MissionFormDrawer'
import { LoadFailure, LoadMore } from './parts'

const columns: Column<MissionSummary>[] = [
  { header: 'Mission trip', accessor: (m) => stacked(<span className="font-semibold">{m.title}</span>, `${m.occurrence_code}, ${m.cycle_label}`) },
  { header: 'Arrival', accessor: (m) => date(m.starts_on) },
  { header: 'Departure', accessor: (m) => date(m.ends_on) },
  { header: 'Kenya coordinator', accessor: (m) => m.kenya_coordinator_name || unknown('Nobody yet') },
  { header: 'Phase', accessor: (m) => <StatusPill label={label(m.phase)} tone={phaseTone[m.phase]} /> },
  { header: 'Revision', align: 'right', accessor: (m) => m.programme_revision },
]

export function MissionsPage() {
  const navigate = useNavigate()
  const { canCreate } = useMissionsAccess()
  const { filters, setFilters, list, rows } = useMissions()
  const [isAdding, setIsAdding] = useState(false)
  const { archived } = filters

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{archived ? 'Archived mission trips' : 'Mission trips'}</h1>
          <p className="text-sm text-ink-soft">Annual trips with their school visits, retreat, volunteers, logistics and approvals.</p>
        </div>
        {canCreate && (
          <Button variant="primary" onClick={() => setIsAdding(true)}>
            <Plus className="size-4" aria-hidden="true" />
            New mission trip
          </Button>
        )}
      </div>
      <RecordsToggle archived={archived} onChange={(next) => setFilters({ archived: next })} />
      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search mission trips"
          value={filters.search}
          placeholder="Search by title"
          maxLength={MAX_SEARCH}
          onChange={(search) => setFilters({ search })}
        />
        <FilterSelect
          label="Phase"
          allLabel="All phases"
          value={filters.phase || 'all'}
          options={EVENT_PHASES}
          optionLabel={label}
          onChange={(phase) => setFilters({ phase: phase === 'all' ? '' : phase })}
          className="md:w-52"
        />
      </div>
      {list.isError ? (
        <LoadFailure message={loadFailure(list.error, 'Mission trips', TRIP_WORDS)} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table
            columns={columns}
            rows={rows}
            rowKey={(m) => m.id}
            loading={list.isPending}
            emptyMessage={archived ? 'No archived mission trips match these filters.' : 'No mission trips match these filters.'}
            onRowClick={(m) => void navigate(hrefOf(m))}
          />
          <LoadMore list={list} what="mission trips" />
        </>
      )}
      {isAdding && <MissionFormDrawer trip={null} onClose={() => setIsAdding(false)} onSaved={(saved) => void navigate(hrefOf(saved))} />}
    </div>
  )
}
