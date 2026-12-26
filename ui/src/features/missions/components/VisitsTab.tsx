import { useState } from 'react'
import { Link } from 'react-router-dom'
import { count, date, stacked, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { RowAction } from '@/components/ui/RecordActions'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import type { Mission, SchoolVisit } from '../api/types'
import { useVisits } from '../hooks/queries'
import { label, phaseTone } from '../model/enums'
import { loadFailure, TRIP_WORDS } from '../model/errors'
import { canChange, canRecord, hrefOf, isMovable } from '../model/viewModels'
import { CodePill, LoadFailure, LoadMore, SavedNote, SectionHeading } from './parts'
import { NewVisitDrawer, SchoolVisitDrawer } from './SchoolVisitDrawer'

const columns: Column<SchoolVisit>[] = [
  {
    header: 'School',
    accessor: (v) =>
      stacked(
        <Link to={hrefOf(v)} className="font-medium text-action hover:underline">
          {v.school_name}
        </Link>,
        v.contact_name ? `Contact: ${v.contact_name}` : 'No contact yet',
      ),
  },
  { header: 'Date', accessor: (v) => date(v.starts_on) },
  { header: 'Confirmation', accessor: (v) => stacked(<CodePill code={v.confirmation} />, v.confirmation_reference || 'No reference yet') },
  { header: 'Phase', accessor: (v) => <StatusPill label={label(v.phase)} tone={phaseTone[v.phase]} /> },
  { header: 'Planned students', align: 'right', accessor: (v) => count(v.planned_count) },
  { header: 'Actual students', align: 'right', accessor: (v) => (v.phase === 'CANCELLED' ? unknown('Cancelled') : count(v.actual_count)) },
]

export function VisitsTab({ trip }: Readonly<{ trip: Mission }>) {
  const { list, rows } = useVisits(trip.id)
  const [openId, setOpenId] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const visit = rows.find((row) => row.id === openId) ?? null
  const mayEdit = (v: SchoolVisit) => canChange(v) || canRecord(v)
  const actions: Column<SchoolVisit> = { header: 'Actions', accessor: (v) => mayEdit(v) && <RowAction label="Edit" onClick={() => setOpenId(v.id)} /> }
  const close = (message: string | null) => {
    setOpenId(null)
    if (message) setNote(message)
  }

  return (
    <div className="space-y-4">
      <SectionHeading title="School visits">
        {trip.can_reschedule && isMovable(trip) && (
          <Button variant="primary" onClick={() => setOpenId('new')}>
            Add visit
          </Button>
        )}
      </SectionHeading>
      <SavedNote message={note} />
      {list.isError ? (
        <LoadFailure message={loadFailure(list.error, 'The school visits', TRIP_WORDS)} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table
            columns={rows.some(mayEdit) ? [...columns, actions] : columns}
            rows={rows}
            rowKey={(v) => v.id}
            loading={list.isPending}
            emptyMessage="No school visits are planned yet."
          />
          <LoadMore list={list} what="visits" />
        </>
      )}
      {openId === 'new' && <NewVisitDrawer trip={trip} onClose={() => close(null)} onSaved={(saved) => close(`The visit to ${saved.school_name} is added.`)} />}
      {visit && <SchoolVisitDrawer key={visit.id} row={visit} onClose={() => close(null)} onSaved={(saved) => close(`The visit to ${saved.school_name} is saved.`)} />}
    </div>
  )
}
