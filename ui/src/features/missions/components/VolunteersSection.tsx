import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { stacked } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { RowAction } from '@/components/ui/RecordActions'
import { Table, type Column } from '@/components/ui/Table'
import { formatDateTime } from '@/lib/dates'
import type { ProgrammeEvent, RetreatDay, RetreatSession, VolunteerAssignment } from '../api/types'
import { useAssignments } from '../hooks/queries'
import { useVolunteerMutations } from '../hooks/useEventPartMutations'
import { label } from '../model/enums'
import { EVENT_WORDS, loadFailure } from '../model/errors'
import { canChange, confirmBooking, confirmRelease } from '../model/viewModels'
import { CodePill, LoadFailure, LoadMore, SavedNote, SectionHeading } from './parts'
import { VolunteerAssignmentDrawer } from './VolunteerAssignmentDrawer'

const columns: Column<VolunteerAssignment>[] = [
  { header: 'Volunteer', accessor: (v) => stacked(v.member_name, label(v.role)) },
  { header: 'Needed for', accessor: (v) => v.place },
  { header: 'From', accessor: (v) => formatDateTime(v.starts_at) },
  { header: 'Until', accessor: (v) => formatDateTime(v.ends_at) },
  { header: 'Booking', accessor: (v) => (v.exclusive ? stacked('Only here', `${v.buffer_before} min before, ${v.buffer_after} min after`) : 'Can overlap') },
  { header: 'Status', accessor: (v) => <CodePill code={v.status} /> },
]

interface TableProps {
  eventId: string
  dayId?: string | null
}

/** Bookings with their confirm and release steps. Whoever runs one day sees that day’s bookings here without the event around it. */
export function VolunteerTable({ eventId, dayId = null }: Readonly<TableProps>) {
  const { list, rows } = useAssignments(eventId, dayId)
  const { form, confirm, release } = useVolunteerMutations()
  const [note, setNote] = useState<string | null>(null)
  const [asking, setAsking] = useState<{ step: 'confirm' | 'release'; booking: VolunteerAssignment } | null>(null)
  const ask = (step: 'confirm' | 'release', booking: VolunteerAssignment) => {
    form.clear()
    setNote(null)
    setAsking({ step, booking })
  }
  const canAct = (v: VolunteerAssignment) => v.can_edit && v.status !== 'RELEASED'
  const actions: Column<VolunteerAssignment> = {
    header: 'Actions',
    accessor: (v) =>
      canAct(v) && (
        <div className="flex gap-1">
          {v.status === 'PROPOSED' && <RowAction label="Confirm" onClick={() => ask('confirm', v)} />}
          <RowAction label="Release" onClick={() => ask('release', v)} />
        </div>
      ),
  }
  const finish = (saved: VolunteerAssignment) => {
    setAsking(null)
    setNote(saved.status === 'CONFIRMED' ? `${saved.member_name} is confirmed.` : `${saved.member_name} is released.`)
  }

  if (list.isError) return <LoadFailure message={loadFailure(list.error, 'The volunteers', EVENT_WORDS)} retry={list.refetch} busy={list.isFetching} />
  return (
    <div className="space-y-4">
      <SavedNote message={note} />
      <Table
        columns={rows.some(canAct) ? [...columns, actions] : columns}
        rows={rows}
        rowKey={(v) => v.id}
        loading={list.isPending}
        emptyMessage="No volunteers are booked yet."
      />
      <LoadMore list={list} what="volunteers" />
      <ConfirmActionDialog
        asking={asking && (asking.step === 'confirm' ? confirmBooking(asking.booking) : confirmRelease(asking.booking))}
        form={form}
        onConfirm={() => asking && (asking.step === 'confirm' ? confirm : release)(asking.booking, finish)}
        onClose={() => setAsking(null)}
      />
      {form.modal}
    </div>
  )
}

interface Props {
  event: ProgrammeEvent
  days?: readonly RetreatDay[]
  sessions?: readonly RetreatSession[]
}

export function VolunteersSection({ event, days, sessions }: Readonly<Props>) {
  const [isProposing, setIsProposing] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  return (
    <section aria-label="Volunteers" className="space-y-4">
      <SectionHeading title="Volunteers">{canChange(event) && <Button onClick={() => setIsProposing(true)}>Propose volunteer</Button>}</SectionHeading>
      <SavedNote message={note} />
      <VolunteerTable eventId={event.id} />
      {isProposing && (
        <VolunteerAssignmentDrawer
          event={event}
          days={days}
          sessions={sessions}
          onClose={() => setIsProposing(false)}
          onSaved={(saved) => {
            setIsProposing(false)
            setNote(`${saved.member_name} is proposed. Confirm them to book the time.`)
          }}
        />
      )}
    </section>
  )
}
