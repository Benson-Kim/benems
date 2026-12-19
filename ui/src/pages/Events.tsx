import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { CalendarDays, CalendarOff, GraduationCap, Plus } from 'lucide-react'
import { Table, type Column } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { ModalButton } from '@/components/ui/Modal'
import { EventFormPanel } from '@/components/ui/EventFormPanel'
import { StatTile } from '@/components/dashboard/StatTile'
import { count, pill, unknown } from '@/components/programme/cells'
import { fetchEvents, formatSchedule, rootEventTypes, type EventQuery, type EventRow } from '@/lib/events'
import { label, missionPhases } from '@/lib/missions'

const columns: Column<EventRow>[] = [
  {
    header: 'Event',
    accessor: (e) => (
      <div>
        <p className="font-semibold text-ink">{e.title}</p>
        <p className="text-xs text-ink-soft">{e.edition ?? 'Edition not verified'}</p>
      </div>
    ),
  },
  { header: 'Type', accessor: (e) => label(e.type) },
  { header: 'Date', accessor: (e) => formatSchedule(e.schedule) ?? unknown('Not set') },
  { header: 'Phase', accessor: (e) => pill(e.phase) },
  { header: 'Child events', accessor: (e) => count(e.childEvents), align: 'right' },
  {
    header: 'RSVP confirmed',
    accessor: (e) => <span className="tabular-nums">{`${e.rsvpConfirmed} of ${e.participants}`}</span>,
    align: 'right',
  },
  { header: 'Graduates attended', accessor: (e) => count(e.graduatesAttended), align: 'right' },
]

export function Events() {
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [type, setType] = useState<EventQuery['type']>('all')
  const [phase, setPhase] = useState<EventQuery['phase']>('all')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [adding, setAdding] = useState(false)

  const query: EventQuery = { search, type, phase, page, pageSize }
  const { data, isPending, isError } = useQuery({
    queryKey: ['events', query],
    queryFn: () => fetchEvents(query),
    placeholderData: keepPreviousData,
  })

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">Events</h1>
          <p className="text-sm text-ink-soft">Mission trips, GND, graduate charity, Harambee and other gatherings in one list.</p>
        </div>
        <ModalButton variant="primary" className="inline-flex items-center gap-2" onClick={() => setAdding(true)}>
          <Plus className="size-4" aria-hidden="true" />
          New event
        </ModalButton>
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        <StatTile label="Events" value={data?.total ?? '—'} hint="Matching the filters below" icon={CalendarDays} />
        <StatTile
          label="Graduate event engagement"
          value={data?.engagedGraduates ?? '—'}
          hint="Distinct linked graduates who attended"
          icon={GraduationCap}
        />
        <StatTile label="Date not set" value={data?.undated ?? '—'} hint="Planned without a confirmed date" icon={CalendarOff} />
      </div>

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search events"
          value={search}
          placeholder="Search by title or edition"
          onChange={(next) => {
            setSearch(next)
            setPage(1)
          }}
        />
        <FilterSelect
          label="Type"
          allLabel="All types"
          value={type}
          options={rootEventTypes}
          optionLabel={label}
          onChange={(next) => {
            setType(next)
            setPage(1)
          }}
          className="md:w-52"
        />
        <FilterSelect
          label="Phase"
          allLabel="All phases"
          value={phase}
          options={missionPhases}
          optionLabel={label}
          onChange={(next) => {
            setPhase(next)
            setPage(1)
          }}
          className="md:w-52"
        />
      </div>

      {isError ? (
        <p className="text-sm text-danger">Events could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={columns}
            rows={data?.rows ?? []}
            rowKey={(e) => e.id}
            loading={isPending}
            emptyMessage="No events match these filters."
            onRowClick={(e) => navigate(e.href)}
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
            itemLabel="events"
          />
        </div>
      )}

      {adding && (
        <EventFormPanel onClose={() => setAdding(false)} onSaved={(saved) => navigate(`/events/${saved.id}`)} />
      )}
    </div>
  )
}
