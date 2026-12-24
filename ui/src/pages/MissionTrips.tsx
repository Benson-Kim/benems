import { eventContext, grantContext, organizationContext } from '@/lib/authContext'
import { useEffect, useEffectEvent, useMemo, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { currentLocationTarget, readHandedNotice } from '@/lib/routeState'
import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { ActionNotice } from '@/components/ui/ActionNotice'
import { ArchiveRecordModal, DeleteRecordModal, RecordsToggle, RowAction } from '@/components/ui/RecordActions'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { useRecordAction } from '@/components/ui/useRecordAction'
import { MissionFormPanel } from '@/components/programme/MissionFormPanel'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { Pagination } from '@/components/ui/Pagination'
import { SearchInput } from '@/components/ui/SearchInput'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import { archiveEvent, deleteEvent, fetchEventFootprint, restoreEvent } from '@/lib/events'
import { fetchMissions, label, missionPhases, phaseTone, readinessTone, type MissionQuery, type MissionRow } from '@/lib/missions'
import { Button } from '@/components/ui/Button'

const dateOrUnknown = (iso: string | null) => (iso ? formatDate(iso) : <span className="text-ink-soft">Not set</span>)

const columns: Column<MissionRow>[] = [
  {
    header: 'Mission trip',
    sortKey: 'title',
    accessor: (m) => (
      <div>
        <p className="font-semibold text-ink">{m.title}</p>
        <p className="text-xs text-ink-soft">{m.cycleLabel}</p>
      </div>
    ),
  },
  { header: 'Arrival', sortKey: 'arrival', accessor: (m) => dateOrUnknown(m.plannedArrival) },
  { header: 'Departure', sortKey: 'departure', accessor: (m) => dateOrUnknown(m.plannedDeparture) },
  { header: 'Phase', sortKey: 'phase', accessor: (m) => <StatusPill label={label(m.phase)} tone={phaseTone[m.phase]} /> },
  { header: 'Readiness', sortKey: 'readiness', accessor: (m) => <StatusPill label={label(m.readiness)} tone={readinessTone[m.readiness]} /> },
  { header: 'School visits', sortKey: 'schoolVisits', accessor: (m) => <span className="tabular-nums">{m.schoolVisits}</span>, align: 'right' },
  { header: 'Team', sortKey: 'team', accessor: (m) => <span className="tabular-nums">{m.team}</span>, align: 'right' },
]

export function MissionTrips() {
  const user = useSignedInUser()
  const canEdit = can(user, 'event.edit', grantContext())
  const canDelete = can(user, 'event.delete', grantContext())
  const canCreate = can(user, 'event.edit', organizationContext())
  // Row actions also need EVENT scope over that mission
  const mayEdit = (id: string) => canEdit && can(user, 'event.edit', eventContext(id))
  const mayDelete = (id: string) => canDelete && can(user, 'event.delete', eventContext(id))
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [phase, setPhase] = useState<MissionQuery['phase']>('all')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [sort, setSort] = useState<SortState | null>(null)
  const [adding, setAdding] = useState(false)
  const [archived, setArchived] = useState(false)
  const [archiving, setArchiving] = useState<MissionRow | null>(null)
  const [deleting, setDeleting] = useState<MissionRow | null>(null)
  const location = useLocation()
  const handedNotice = readHandedNotice(location.state)
  const { notice, act, busy } = useRecordAction(
    'This mission trip changed since the list loaded. The list is now up to date, so try again.',
    handedNotice,
  )
  const hasHandedNotice = Boolean(handedNotice)
  const clearHandedNotice = useEffectEvent(() => {
    void navigate(currentLocationTarget(location), { replace: true, state: null })
  })
  useEffect(() => {
    if (hasHandedNotice) clearHandedNotice()
  }, [hasHandedNotice])

  const actions: Column<MissionRow> = {
    header: 'Actions',
    accessor: (m) =>
      archived ? (
        <div className="flex gap-1">
          {mayEdit(m.id) && (
            <RowAction
              label="Restore"
              disabled={busy}
              onClick={() => void act(() => restoreEvent(m.id, m.version), `${m.title} is restored to the current list.`)}
            />
          )}
          {mayDelete(m.id) && <RowAction label="Delete" danger disabled={busy} onClick={() => setDeleting(m)} />}
        </div>
      ) : mayEdit(m.id) ? (
        <RowAction label="Archive" disabled={busy} onClick={() => setArchiving(m)} />
      ) : null,
  }
  const archivingRecord = useMemo(() => (archiving ? { ...archiving, name: archiving.title } : null), [archiving])
  const deletingRecord = useMemo(() => (deleting ? { ...deleting, name: deleting.title } : null), [deleting])
  const hasActions = archived ? canEdit || canDelete : canEdit
  const footprint = useQuery({
    queryKey: ['event-footprint', deleting?.id],
    queryFn: () => fetchEventFootprint(deleting!.id),
    enabled: Boolean(deleting),
  })

  const query: MissionQuery = { search, phase, archived, page, pageSize, sort }
  const { data, isPending, isError, isPlaceholderData } = useQuery({
    queryKey: ['missions', query],
    queryFn: () => fetchMissions(query),
    placeholderData: (prev, prevQuery) => ((prevQuery?.queryKey[1] as MissionQuery | undefined)?.archived === query.archived ? prev : undefined),
  })

  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize))
  if (data && !isPlaceholderData && page > lastPage) {
    setPage(lastPage)
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{archived ? 'Archived mission trips' : 'Mission trips'}</h1>
          <p className="text-sm text-ink-soft">
            {archived
              ? 'Restore a mission trip, or delete it for good.'
              : 'Annual trips with their school visits, retreat, logistics and readiness.'}
          </p>
        </div>
        {canCreate && (
          <Button variant="primary" onClick={() => setAdding(true)}>
            <Plus className="size-4" aria-hidden="true" />
            New mission trip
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

      <div className="flex flex-col gap-3 md:flex-row">
        <SearchInput
          label="Search mission trips"
          value={search}
          placeholder="Search by title or cycle"
          onChange={(next) => {
            setSearch(next)
            setPage(1)
          }}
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
        <p className="text-sm text-danger">Mission trips could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table
            columns={hasActions ? [...columns, actions] : columns}
            rows={data?.rows ?? []}
            rowKey={(m) => m.id}
            loading={isPending}
            emptyMessage={archived ? 'No archived mission trips match these filters.' : 'No mission trips match these filters.'}
            onRowClick={(m) => navigate(`/missions/${encodeURIComponent(m.id)}`)}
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
            itemLabel="mission trips"
          />
        </div>
      )}

      {canCreate && adding && <MissionFormPanel onClose={() => setAdding(false)} onSaved={(saved) => { setAdding(false); void navigate(`/missions/${encodeURIComponent(saved.id)}`) }} />}

      <ArchiveRecordModal
        record={archivingRecord}
        busy={busy}
        onClose={() => setArchiving(null)}
        refusal={notice?.tone === 'alert' ? notice.text : null}
        onConfirm={(m, reason) =>
          act(() => archiveEvent(m.id, m.version, reason), `${m.title} is archived.`, {
            run: (r) => restoreEvent(r.id, r.version),
            done: `${m.title} is restored to the current list.`,
          })
        }
      />

      <DeleteRecordModal
        record={deletingRecord}
        busy={busy}
        alsoRemoves={footprint.data ?? null}
        alsoRemovesLoading={footprint.isLoading}
        alsoRemovesError={footprint.isError}
        onClose={() => setDeleting(null)}
        onConfirm={(m) => void act(() => deleteEvent(m.id, m.version), `${m.title} is deleted.`)}
      />
    </div>
  )
}
