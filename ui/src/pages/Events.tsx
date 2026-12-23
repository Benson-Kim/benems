import { organizationContext } from '@/lib/authContext'
import { useEffect, useEffectEvent, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { currentLocationTarget, readHandedNotice } from '@/lib/routeState'
import { useQuery } from '@tanstack/react-query'
import { CalendarDays, CalendarOff, GraduationCap, Plus } from 'lucide-react'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { EventFormPanel } from '@/components/ui/EventFormPanel'
import { RecordsToggle } from '@/components/ui/RecordActions'
import { ActionNotice } from '@/components/ui/ActionNotice'
import type { Notice } from '@/components/ui/useRecordAction'
import { StatTile } from '@/components/dashboard/StatTile'
import { count, pill, unknown } from '@/components/programme/cells'
import { fetchEvents, formatSchedule, rootEventTypes, type EventQuery, type EventRow } from '@/lib/events'
import { label, missionPhases } from '@/lib/missions'
import { Button } from '@/components/ui/Button'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'

const columns: Column<EventRow>[] = [
  {
    header: 'Event',
    sortKey: 'title',
    accessor: (e) => (
      <div>
        <p className="font-semibold text-ink">{e.title}</p>
        <p className="text-xs text-ink-soft">{e.edition ?? 'Edition not verified'}</p>
      </div>
    ),
  },
  { header: 'Type', sortKey: 'type', accessor: (e) => label(e.type) },
  { header: 'Date', sortKey: 'date', accessor: (e) => formatSchedule(e.schedule) ?? unknown('Not set') },
  { header: 'Phase', sortKey: 'phase', accessor: (e) => pill(e.phase) },
  { header: 'Child events', sortKey: 'childEvents', accessor: (e) => count(e.childEvents), align: 'right' },
  {
    header: 'RSVP confirmed',
    sortKey: 'rsvpConfirmed',
    accessor: (e) => <span className="tabular-nums">{`${e.rsvpConfirmed} of ${e.participants}`}</span>,
    align: 'right',
  },
  { header: 'Graduates attended', sortKey: 'graduatesAttended', accessor: (e) => count(e.graduatesAttended), align: 'right' },
]

export function Events() {
  const navigate = useNavigate()
  const location = useLocation()
  const user = useSignedInUser()
  const handedNotice = readHandedNotice(location.state)
  const [notice, setNotice] = useState<Notice | null>(handedNotice)
  const handedNoticeKey = handedNotice ? `${handedNotice.tone}:${handedNotice.text}` : ''
  const [prevHandedNoticeKey, setPrevHandedNoticeKey] = useState(handedNoticeKey)
  if (handedNoticeKey !== prevHandedNoticeKey) {
    setPrevHandedNoticeKey(handedNoticeKey)
    if (handedNotice) setNotice(handedNotice)
  }
  const hasHandedNotice = Boolean(handedNotice)
  const clearHandedNotice = useEffectEvent(() => {
    void navigate(currentLocationTarget(location), { replace: true, state: null })
  })
  useEffect(() => {
    if (hasHandedNotice) clearHandedNotice()
  }, [hasHandedNotice])
  // New events are organisation-wide records, so event-scoped coordinators cannot create them
  const canCreate = can(user, 'event.edit', organizationContext())
  const [search, setSearch] = useState('')
  const [type, setType] = useState<EventQuery['type']>('all')
  const [phase, setPhase] = useState<EventQuery['phase']>('all')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)
  const [archived, setArchived] = useState(false)
  const [adding, setAdding] = useState(false)

  const query: EventQuery = { search, type, phase, archived, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['events', query],
    queryFn: () => fetchEvents(query),
    placeholderData: (prev, prevQuery) => ((prevQuery?.queryKey[1] as EventQuery | undefined)?.archived === query.archived ? prev : undefined),
  })

  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize))
  if (data && !isPlaceholderData && page > lastPage) {
    setPage(lastPage)
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">Events</h1>
          <p className="text-sm text-ink-soft">Mission trips, GND, graduate charity, Harambee and other gatherings in one list.</p>
        </div>
        {canCreate && (
          <Button variant="primary" onClick={() => setAdding(true)}>
            <Plus className="size-4" aria-hidden="true" />
            New event
          </Button>
        )}
      </div>

      <RecordsToggle
        archived={archived}
        onChange={(next) => {
          setArchived(next)
          setPage(1)
        }}
      />

      <ActionNotice notice={notice} />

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
            emptyMessage={archived ? "No archived events match these filters." : "No events match these filters."}
            onRowClick={(e) => navigate(e.href)}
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
            itemLabel="events"
          />
        </div>
      )}

      {canCreate && adding && (
        <EventFormPanel onClose={() => setAdding(false)} onSaved={(saved) => { setAdding(false); void navigate(`/events/${encodeURIComponent(saved.id)}`) }} />
      )}
    </div>
  )
}
