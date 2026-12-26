import { useState } from 'react'
import { Link } from 'react-router-dom'
import { date } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import type { Mission, ProgrammeEvent } from '../api/types'
import { useActivities } from '../hooks/queries'
import { label, phaseTone } from '../model/enums'
import { loadFailure, TRIP_WORDS } from '../model/errors'
import { hrefOf, isMovable } from '../model/viewModels'
import { EventFormDrawer } from './EventFormDrawer'
import { LoadFailure, LoadMore, SavedNote, SectionHeading } from './parts'

const columns: Column<ProgrammeEvent>[] = [
  {
    header: 'Activity',
    accessor: (e) => (
      <Link to={hrefOf(e)} className="font-medium text-action hover:underline">
        {e.title}
      </Link>
    ),
  },
  { header: 'Type', accessor: (e) => label(e.type) },
  { header: 'First day', accessor: (e) => date(e.starts_on) },
  { header: 'Last day', accessor: (e) => date(e.ends_on) },
  { header: 'Phase', accessor: (e) => <StatusPill label={label(e.phase)} tone={phaseTone[e.phase]} /> },
]

/** Everything planned under one trip. Each part keeps its own phase. */
export function ActivitiesTable({ trip }: Readonly<{ trip: Mission }>) {
  const { list, rows } = useActivities(trip.id)
  const [isAdding, setIsAdding] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  return (
    <section aria-label="Activities" className="space-y-4">
      <SectionHeading title="Activities">
        {trip.can_reschedule && isMovable(trip) && <Button onClick={() => setIsAdding(true)}>Add another activity</Button>}
      </SectionHeading>
      <SavedNote message={note} />
      {list.isError ? (
        <LoadFailure message={loadFailure(list.error, 'The activities', TRIP_WORDS)} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table columns={columns} rows={rows} rowKey={(e) => e.id} loading={list.isPending} emptyMessage="No activities are planned yet." />
          <LoadMore list={list} what="activities" />
        </>
      )}
      {isAdding && (
        <EventFormDrawer
          event={null}
          parent={trip}
          onClose={() => setIsAdding(false)}
          onSaved={(saved) => {
            setIsAdding(false)
            setNote(`${saved.title} is added.`)
          }}
        />
      )}
    </section>
  )
}
