import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Archive, ArrowLeft, ClipboardCheck, GraduationCap, Pencil, UserCheck } from 'lucide-react'
import { EventFormPanel } from '@/components/ui/EventFormPanel'
import { Modal } from '@/components/ui/Modal'
import { ArchiveRecordModal } from '@/components/ui/RecordActions'
import { EditedStamp } from '@/components/ui/EditedStamp'
import { Table, type Column } from '@/components/ui/Table'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { StatTile } from '@/components/dashboard/StatTile'
import { Field } from '@/components/programme/Field'
import { EventBudget } from '@/components/programme/EventBudget'
import { date, pill, unknown } from '@/components/programme/cells'
import { formatDate } from '@/lib/dates'
import {
  archiveEvent,
  deleteEvent,
  fetchEvent,
  formatSchedule,
  graduateOf,
  graduatesAttended,
  isEventQuery,
  restoreEvent,
  eventFootprint,
} from '@/lib/events'
import { ConflictError } from '@/lib/mockStore'
import { label, memberName } from '@/lib/missions'
import type { EventRecord, Participant } from '@/lib/missionTypes'
import { Button } from '@/components/ui/Button'

const participantColumns: Column<Participant>[] = [
  { header: 'Member', accessor: (p) => <span className="font-medium">{memberName(p.memberId)}</span>, sortValue: (p) => memberName(p.memberId) },
  { header: 'Group', accessor: (p) => label(p.group), sortValue: (p) => label(p.group) },
  { header: 'Graduate link', accessor: (p) => graduateOf(p.memberId) ?? unknown('No graduate link'), sortValue: (p) => graduateOf(p.memberId) },
  { header: 'RSVP', accessor: (p) => pill(p.rsvp), sortValue: (p) => label(p.rsvp) },
  { header: 'Attendance', accessor: (p) => pill(p.attendance), sortValue: (p) => label(p.attendance) },
]

function Metrics({ event }: { event: EventRecord }) {
  const { participants } = event
  const confirmed = participants.filter((p) => p.rsvp === 'CONFIRMED').length
  const recorded = participants.filter((p) => p.attendance !== 'NOT_RECORDED').length
  return (
    <div className="grid gap-4 sm:grid-cols-3">
      <StatTile
        label="Graduates attended"
        value={graduatesAttended(participants).size}
        hint="Linked graduates with attendance recorded"
        icon={GraduationCap}
      />
      <StatTile label="RSVP confirmed" value={`${confirmed} of ${participants.length}`} hint="Counted apart from attendance" icon={UserCheck} />
      <StatTile
        label="Attendance recorded"
        value={`${recorded} of ${participants.length}`}
        hint="Attended, absent or excused"
        icon={ClipboardCheck}
      />
    </div>
  )
}

type Notice = { tone: 'status' | 'alert'; text: string }

export function EventDetail() {
  const { eventId = '' } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [archiving, setArchiving] = useState(false)
  const [notice, setNotice] = useState<Notice | null>(null)
  const { data: event, isPending, isError } = useQuery({ queryKey: ['event', eventId], queryFn: () => fetchEvent(eventId) })

  const change = useMutation({
    mutationFn: ({ run }: { run: () => Promise<unknown>; done: string }) => run(),
    onSuccess: (_, { done }) => setNotice({ tone: 'status', text: done }),
    onError: (err) =>
      setNotice({
        tone: 'alert',
        text:
          err instanceof ConflictError
            ? 'This event changed since the page loaded. The page is now up to date, so try again.'
            : 'That did not work. Try again.',
      }),
    onSettled: () => queryClient.invalidateQueries({ predicate: isEventQuery }),
  })

  if (isPending) return <p className="text-sm text-ink-soft">Loading event…</p>
  if (isError) return <p className="text-sm text-danger">This event could not be loaded. Try again shortly.</p>
  if (!event) return <p className="text-sm text-ink-soft">No event with this reference.</p>
  const footprint = deleting ? eventFootprint(event.id) : null

  return (
    <div className="animate-content-in space-y-6">
      <Link to="/events" className="inline-flex items-center gap-1.5 text-sm font-medium text-action">
        <ArrowLeft className="size-4" /> Events
      </Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{event.title}</h1>
          <EditedStamp record={event} />
        </div>
        {!event.archivedAt && (
          <div className="flex gap-2">
            <Button onClick={() => setEditing(true)}>
              <Pencil className="size-4" aria-hidden="true" />
              Edit
            </Button>
            <Button
              disabled={change.isPending}
              onClick={() => setArchiving(true)}
            >
              <Archive className="size-4" aria-hidden="true" />
              Archive
            </Button>
          </div>
        )}
      </div>
      {event.archivedAt && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-warning/40 bg-warning/10 px-4 py-3">
          <p className="text-sm text-ink">
            Archived on {formatDate(event.archivedAt.slice(0, 10))}. It is hidden from the events list and counts.
            {event.archiveReason && ` Reason: ${event.archiveReason}`}
          </p>
          <div className="flex gap-2">
            <Button
              disabled={change.isPending}
              onClick={() =>
                change.mutate({ run: () => restoreEvent(event.id, event.version), done: 'This event is restored to the events list.' })
              }
            >
              Restore
            </Button>
            <Button variant="danger" onClick={() => setDeleting(true)}>
              Delete
            </Button>
          </div>
        </div>
      )}
      {notice && (
        <p
          role={notice.tone}
          className={`rounded-lg px-3 py-2 text-sm ${notice.tone === 'alert' ? 'bg-danger/10 text-danger' : 'bg-success/10 text-success'}`}
        >
          {notice.text}
        </p>
      )}
      <Metrics event={event} />
      <dl className="grid gap-5 rounded-xl border border-line bg-surface p-5 sm:grid-cols-2 lg:grid-cols-4">
        <Field name="Type">{label(event.type)}</Field>
        <Field name="Edition">{event.edition ?? unknown('Not verified')}</Field>
        <Field name="Owner">{memberName(event.ownerId)}</Field>
        <Field name="Phase">{pill(event.phase)}</Field>
        <Field name="Scheduled">{formatSchedule(event.schedule) ?? unknown('Not set')}</Field>
        <Field name="Venue">{event.venue ?? unknown('Not set')}</Field>
        <Field name="Actual date">{date(event.actualDate)}</Field>
        <Field name="Outcome">{event.outcome ?? unknown()}</Field>
      </dl>
      <Table columns={participantColumns} rows={event.participants} rowKey={(p) => p.memberId} />
      <InfoPanel title="RSVP and attendance are separate">
        <p>
          Confirmed is a reply, not attendance. Not recorded means nobody has taken attendance yet; it is not absent. Only
          attended members with a graduate link count towards graduate event engagement.
        </p>
      </InfoPanel>
      <EventBudget eventId={event.id} readOnly={Boolean(event.archivedAt)} />

      {editing && (
        <EventFormPanel
          event={event}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setEditing(false)
            setNotice({ tone: 'status', text: 'Your changes are saved.' })
          }}
        />
      )}

      <Modal
        open={deleting}
        onClose={() => setDeleting(false)}
        title="Delete for good?"
        size="sm"
        footer={
          <>
            <Button onClick={() => setDeleting(false)}>Cancel</Button>
            <Button
              variant="danger"
              onClick={() => {
                setDeleting(false)
                change.mutate(
                  { run: () => deleteEvent(event.id, event.version), done: '' },
                  { onSuccess: () => navigate('/events', { replace: true }) },
                )
              }}
            >
              Delete
            </Button>
          </>
        }
      >
        <p className="text-sm text-ink">
          {event.title} ({event.id}) and its participant list will be removed from the records{footprint && `, together with its ${footprint}`}. This cannot be undone.
        </p>
      </Modal>
      <ArchiveRecordModal
        record={archiving ? { id: event.id, name: event.title } : null}
        onClose={() => setArchiving(false)}
        onConfirm={(_, reason) =>
          change.mutate({
            run: () => archiveEvent(event.id, event.version, reason),
            done: 'This event is archived. Restore it here, or delete it for good.',
          })
        }
      />
    </div>
  )
}
