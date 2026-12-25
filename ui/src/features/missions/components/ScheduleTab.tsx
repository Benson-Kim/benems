import { useMemo, useState } from 'react'
import { date, stacked, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { Table, type Column } from '@/components/ui/Table'
import { formatDateTime } from '@/lib/dates'
import type { Mission, ScheduleChange } from '../api/types'
import { useActivities, useRetreatDays, useScheduleChanges, useSessions } from '../hooks/queries'
import { loadFailure, TRIP_WORDS } from '../model/errors'
import { isMovable, scheduleFieldLabel, scheduleValue, subjectName } from '../model/viewModels'
import { LoadFailure, LoadMore, SavedNote, SectionHeading } from './parts'
import { RescheduleDrawer } from './RescheduleDrawer'

/** What the ids in the history stand for, as far as those parts are still there to read. */
function useNames(trip: Mission) {
  const { rows } = useActivities(trip.id)
  const { days } = useRetreatDays(trip.plan?.retreat_id ?? null)
  const { sessions } = useSessions(days.map((day) => day.id))
  return useMemo(
    () =>
      new Map([
        [trip.id, trip.title],
        ...rows.map((event) => [event.id, event.title] as const),
        ...days.map((day) => [day.id, `Retreat day ${day.day_number}`] as const),
        ...sessions.map((session) => [session.id, session.title] as const),
      ]),
    [trip.id, trip.title, rows, days, sessions],
  )
}

export function ScheduleTab({ trip }: Readonly<{ trip: Mission }>) {
  const { list, rows } = useScheduleChanges(trip.id)
  const names = useNames(trip)
  const [isMoving, setIsMoving] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const columns: Column<ScheduleChange>[] = [
    { header: 'Changed', accessor: (c) => stacked(formatDateTime(c.changed_at), `Revision ${c.programme_revision}`) },
    { header: 'Part', accessor: (c) => <span className="font-medium">{subjectName(c, names)}</span> },
    { header: 'What', accessor: (c) => scheduleFieldLabel(c) },
    { header: 'From', accessor: (c) => scheduleValue(c, c.from_value) ?? unknown('Not set') },
    { header: 'To', accessor: (c) => scheduleValue(c, c.to_value) ?? unknown('Not set') },
  ]
  return (
    <div className="space-y-6">
      <SectionHeading title="Schedule">
        {trip.can_reschedule && isMovable(trip) && (
          <Button variant="primary" onClick={() => setIsMoving(true)}>
            Reschedule
          </Button>
        )}
      </SectionHeading>
      <SavedNote message={note} />
      <p className="text-sm text-ink">
        Arrival {date(trip.starts_on)}, departure {date(trip.ends_on)}. This is revision {trip.programme_revision} of the plan.
      </p>
      {list.isError ? (
        <LoadFailure message={loadFailure(list.error, 'The schedule history', TRIP_WORDS)} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table columns={columns} rows={rows} rowKey={(c) => c.id} loading={list.isPending} emptyMessage="No date has changed since the trip was planned." />
          <LoadMore list={list} what="changes" />
        </>
      )}
      <InfoPanel title="What a move does">
        <p>
          The visits, the retreat and booked volunteers move together or not at all. A move starts a new revision, so the plan needs approval again. This history
          can only be added to.
        </p>
      </InfoPanel>
      {isMoving && (
        <RescheduleDrawer
          trip={trip}
          onClose={() => setIsMoving(false)}
          onMoved={(saved) => {
            setIsMoving(false)
            setNote(`The programme has moved. The plan is now at revision ${saved.programme_revision} and needs approval again.`)
          }}
        />
      )}
    </div>
  )
}
