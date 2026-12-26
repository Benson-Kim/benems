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
import type { ProgrammeEvent } from '../api/types'
import { useEvents } from '../hooks/queries'
import { useMissionsAccess } from '../hooks/useMissionsAccess'
import { EVENT_PHASES, EVENT_TYPES, label, phaseTone } from '../model/enums'
import { EVENT_WORDS, loadFailure } from '../model/errors'
import { hrefOf } from '../model/viewModels'
import { EventFormDrawer } from './EventFormDrawer'
import { GrantedPlaces } from './GrantedPlaces'
import { LoadFailure, LoadMore } from './parts'

const columns: Column<ProgrammeEvent>[] = [
  { header: 'Event', accessor: (e) => stacked(<span className="font-semibold">{e.title}</span>, e.edition || (e.parent_event_id ? 'Part of a mission trip' : '')) },
  { header: 'Type', accessor: (e) => label(e.type) },
  { header: 'First day', accessor: (e) => date(e.starts_on) },
  { header: 'Last day', accessor: (e) => date(e.ends_on) },
  { header: 'Owner', accessor: (e) => e.owner_name || unknown('Nobody yet') },
  { header: 'Phase', accessor: (e) => <StatusPill label={label(e.phase)} tone={phaseTone[e.phase]} /> },
]

export function EventsPage() {
  const navigate = useNavigate()
  const { canCreate } = useMissionsAccess()
  const { filters, setFilters, list, rows } = useEvents()
  const [isAdding, setIsAdding] = useState(false)
  const { archived } = filters

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{archived ? 'Archived events' : 'Events'}</h1>
          <p className="text-sm text-ink-soft">Mission trips, GND, graduate charity, Harambee and other gatherings in one list.</p>
        </div>
        {canCreate && (
          <Button variant="primary" onClick={() => setIsAdding(true)}>
            <Plus className="size-4" aria-hidden="true" />
            New event
          </Button>
        )}
      </div>
      <GrantedPlaces />
      <RecordsToggle archived={archived} onChange={(next) => setFilters({ archived: next })} />
      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput label="Search events" value={filters.search} placeholder="Search by title" maxLength={MAX_SEARCH} onChange={(search) => setFilters({ search })} />
        <FilterSelect
          label="Type"
          allLabel="All types"
          value={filters.type || 'all'}
          options={EVENT_TYPES}
          optionLabel={label}
          onChange={(type) => setFilters({ type: type === 'all' ? '' : type })}
          className="md:w-52"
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
        <LoadFailure message={loadFailure(list.error, 'Events', EVENT_WORDS)} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table
            columns={columns}
            rows={rows}
            rowKey={(e) => e.id}
            loading={list.isPending}
            emptyMessage={archived ? 'No archived events match these filters.' : 'No events match these filters.'}
            onRowClick={(e) => void navigate(hrefOf(e))}
          />
          <LoadMore list={list} what="events" />
        </>
      )}
      {isAdding && <EventFormDrawer event={null} onClose={() => setIsAdding(false)} onSaved={(saved) => void navigate(hrefOf(saved))} />}
    </div>
  )
}
