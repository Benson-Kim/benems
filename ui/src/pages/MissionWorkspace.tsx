import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Archive, ArrowLeft, CalendarCheck, Pencil, School, UserCheck, Users } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { inputClass, labelClass } from '@/lib/formStyles'
import { can } from '@/lib/permissions'
import { signedInUser } from '@/lib/session'
import { ActionNotice } from '@/components/ui/ActionNotice'
import { ArchiveRecordModal, DeleteRecordModal } from '@/components/ui/RecordActions'
import { EditedStamp } from '@/components/ui/EditedStamp'
import { useRecordAction } from '@/components/ui/useRecordAction'
import { MissionFormPanel } from '@/components/programme/MissionFormPanel'
import { EventBudget } from '@/components/programme/EventBudget'
import { MissionAllocations } from '@/components/programme/MissionAllocations'
import { CreateRetreat, ScheduleTab, SchoolVisitsTable } from '@/components/programme/MissionSchedule'
import { Table, type Column } from '@/components/ui/Table'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
import { StatusPill } from '@/components/ui/StatusPill'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { StatTile } from '@/components/dashboard/StatTile'
import { Field } from '@/components/programme/Field'
import { count, date, named, pill, unknown } from '@/components/programme/cells'
import { formatDate } from '@/lib/dates'
import { archiveEvent, deleteEvent, eventFootprint, restoreEvent } from '@/lib/events'
import {
  approvalStatus,
  fetchMission,
  label,
  leaderCompletion,
  memberName,
  missionReadiness,
  phaseTone,
  ratio,
  readinessTone,
  recordSchoolDayCount,
  studentDays,
  type SchoolDayCountChange,
  visitsDelivered,
} from '@/lib/missions'
import type { LogisticsItem, MissionTrip, Participant, RetreatSession, SchoolDayCount, SchoolVisit } from '@/lib/missionTypes'
import { Button } from '@/components/ui/Button'
import { formatCount } from '@/lib/masks'

function PlanTab({ trip }: { trip: MissionTrip }) {
  const readiness = missionReadiness(trip)
  return (
    <div className="space-y-6">
      <dl className="grid gap-5 rounded-xl border border-line bg-surface p-5 sm:grid-cols-2 lg:grid-cols-4">
        <Field name="Cycle">{trip.cycleLabel}</Field>
        <Field name="Planned arrival">{date(trip.plannedArrival)}</Field>
        <Field name="Planned departure">{date(trip.plannedDeparture)}</Field>
        <Field name="Base">{trip.venue}</Field>
        <Field name="US liaison">{memberName(trip.usLiaisonId)}</Field>
        <Field name="Kenya coordinator">{memberName(trip.kenyaCoordinatorId)}</Field>
        <Field name="Programme revision">{trip.programmeRevision}</Field>
        <Field name="Phase and readiness">
          <span className="flex flex-wrap gap-2">
            <StatusPill label={label(trip.phase)} tone={phaseTone[trip.phase]} />
            <StatusPill label={label(readiness)} tone={readinessTone[readiness]} />
          </span>
        </Field>
      </dl>
      <Table
        columns={[
          { header: 'Activity', accessor: (a) => <span className="font-medium">{a.title}</span>, sortValue: (a) => a.title },
          { header: 'Type', accessor: (a) => label(a.type), sortValue: (a) => label(a.type) },
          { header: 'Required', accessor: (a) => (a.required ? 'Required' : 'Optional'), sortValue: (a) => (a.required ? 'Required' : 'Optional') },
          { header: 'Date', accessor: (a) => date(a.date), sortValue: (a) => a.date },
          { header: 'Phase', accessor: (a) => <StatusPill label={label(a.phase)} tone={phaseTone[a.phase]} />, sortValue: (a) => label(a.phase) },
        ]}
        rows={trip.activities}
        rowKey={(a) => a.id}
        emptyMessage="No activities planned yet."
      />
    </div>
  )
}

const teamColumns: Column<Participant>[] = [
  { header: 'Member', accessor: (p) => <span className="font-medium">{memberName(p.memberId)}</span>, sortValue: (p) => memberName(p.memberId) },
  { header: 'Group', accessor: (p) => label(p.group), sortValue: (p) => label(p.group) },
  { header: 'RSVP', accessor: (p) => pill(p.rsvp), sortValue: (p) => label(p.rsvp) },
  { header: 'Attendance', accessor: (p) => pill(p.attendance), sortValue: (p) => label(p.attendance) },
]

const visitColumns: Column<SchoolVisit>[] = [
  { header: 'School', accessor: (v) => named(v.schoolName, `Contact: ${memberName(v.contactMemberId)}`), sortValue: (v) => v.schoolName },
  { header: 'Date', accessor: (v) => date(v.date), sortValue: (v) => v.date },
  {
    header: 'Confirmation',
    sortValue: (v) => label(v.confirmation),
    accessor: (v) => (
      <span className="block space-y-1">
        {pill(v.confirmation)}
        <span className="block text-xs text-ink-soft">{v.confirmationReference ?? 'No reference yet'}</span>
      </span>
    ),
  },
  { header: 'Phase', accessor: (v) => <StatusPill label={label(v.phase)} tone={phaseTone[v.phase]} />, sortValue: (v) => label(v.phase) },
  {
    header: 'Students',
    align: 'right',
    accessor: (v) => (
      <span className="block">
        <span className="block">Planned {count(v.plannedCount)}</span>
        <span className="block text-xs text-ink-soft">Actual {count(v.actualCount)}</span>
      </span>
    ),
  },
]

const sessionColumns: Column<RetreatSession>[] = [
  {
    header: 'Session',
    sortValue: (s) => s.title,
    accessor: (s) => (
      <div>
        <p className="font-medium text-ink">{s.title}</p>
        <p className="text-xs text-ink-soft">{s.objective}</p>
      </div>
    ),
  },
  { header: 'Time', accessor: (s) => (s.start && s.end ? `${s.start} to ${s.end}` : unknown('Not scheduled')), sortValue: (s) => s.start },
  { header: 'Facilitator', accessor: (s) => memberName(s.ownerId), sortValue: (s) => memberName(s.ownerId) },
  { header: 'Version', accessor: (s) => s.version, align: 'right', sortValue: (s) => s.version },
]

const countColumns: Column<SchoolDayCount>[] = [
  { header: 'School', accessor: (c) => <span className="font-medium">{c.schoolName}</span>, sortValue: (c) => c.schoolName },
  { header: 'Planned', accessor: (c) => count(c.planned), align: 'right', sortValue: (c) => c.planned },
  { header: 'Actual', accessor: (c) => count(c.actual), align: 'right', sortValue: (c) => c.actual },
  { header: 'Roster custodian', accessor: (c) => memberName(c.custodianId), sortValue: (c) => memberName(c.custodianId) },
  { header: 'Roster reference', accessor: (c) => c.rosterReference ?? unknown('None yet'), sortValue: (c) => c.rosterReference },
]

type RecordCounts = (change: SchoolDayCountChange) => Promise<boolean>

function CountModal({ day, row, onRecord, onClose }: { day: SchoolDayCountChange['dayNumber']; row: SchoolDayCount; onRecord: RecordCounts; onClose: () => void }) {
  const mayPlan = can(signedInUser, 'mission.editPlannedCount')
  const [planned, setPlanned] = useState(row.planned?.toString() ?? '')
  const [actual, setActual] = useState(row.actual?.toString() ?? '')
  const toCount = (v: string) => (v.trim() === '' ? null : Number(v))
  const save = async () => {
    await onRecord({ dayNumber: day, schoolName: row.schoolName, planned: toCount(planned), actual: toCount(actual) })
    onClose()
  }
  return (
    <Modal
      open
      onClose={onClose}
      title={`${row.schoolName}, day ${day}`}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={() => void save()}>Save counts</Button>
        </>
      }
    >
      <div className="space-y-4">
        <label className={`block ${labelClass}`}>
          Actual students
          <input className={`mt-1.5 ${inputClass}`} inputMode="numeric" value={actual} onChange={(e) => setActual(formatCount(e.target.value))} />
        </label>
        <label className={`block ${labelClass}`}>
          Planned students
          <input className={`mt-1.5 ${inputClass}`} inputMode="numeric" value={planned} disabled={!mayPlan} onChange={(e) => setPlanned(formatCount(e.target.value))} />
        </label>
        <p className="text-sm text-ink-soft">
          Recording an actual count leaves the plan approvals as they are.{!mayPlan && ' Only a mission or retreat coordinator can change the planned count.'}
        </p>
      </div>
    </Modal>
  )
}

function RetreatTab({ trip, onRecord }: { trip: MissionTrip; onRecord?: RecordCounts }) {
  const [dayNumber, setDayNumber] = useState('1')
  const [recording, setRecording] = useState<SchoolDayCount | null>(null)
  const day = trip.retreat.find((d) => String(d.dayNumber) === dayNumber)
  const days = trip.retreat.map((d) => ({ value: String(d.dayNumber), label: `Day ${d.dayNumber}` }))
  const adults = trip.participants.filter((p) => p.group !== 'GRADUATE_ATTENDEE' || day?.attendance[p.memberId])
  return (
    <div className="space-y-6">
      <Tabs id="retreat-days" items={days} value={dayNumber} onChange={setDayNumber} />
      {day && (
        <TabPanel id="retreat-days" items={days} value={dayNumber} className="space-y-6">
          <dl className="grid gap-5 rounded-xl border border-line bg-surface p-5 sm:grid-cols-3">
            <Field name="Date">{date(day.localDate)}</Field>
            <Field name="Venue">{day.venue}</Field>
            <Field name="State">{pill(day.state)}</Field>
          </dl>
          <Table columns={sessionColumns} rows={day.sessions} rowKey={(s) => s.id} emptyMessage="No sessions on this day yet." />
          <Table
            columns={[
              { header: 'Adult', accessor: (p) => <span className="font-medium">{memberName(p.memberId)}</span>, sortValue: (p) => memberName(p.memberId) },
              { header: 'Group', accessor: (p) => label(p.group), sortValue: (p) => label(p.group) },
              {
                header: `Day ${day.dayNumber} attendance`,
                accessor: (p) => pill(day.attendance[p.memberId] ?? 'NOT_RECORDED'),
                sortValue: (p) => label(day.attendance[p.memberId] ?? 'NOT_RECORDED'),
              },
            ]}
            rows={adults}
            rowKey={(p) => p.memberId}
          />
          <Table
            columns={
              onRecord
                ? [
                    ...countColumns,
                    {
                      header: 'Counts',
                      accessor: (c) => (
                        <Button type="button" variant="link" onClick={() => setRecording(c)}>
                          Record
                        </Button>
                      ),
                    },
                  ]
                : countColumns
            }
            rows={day.schoolCounts}
            rowKey={(c) => c.schoolName}
            emptyMessage="No school counts for this day."
          />
          {onRecord && recording && <CountModal day={day.dayNumber} row={recording} onRecord={onRecord} onClose={() => setRecording(null)} />}
        </TabPanel>
      )}
      <InfoPanel title="Student counts only">
        <p>Students appear as school counts per day. Names stay with the roster custodian, referenced by the roster reference.</p>
      </InfoPanel>
    </div>
  )
}

const logisticsColumns: Column<LogisticsItem>[] = [
  { header: 'Item', accessor: (l) => <span className="font-medium">{l.label}</span>, sortValue: (l) => l.label },
  { header: 'Category', accessor: (l) => label(l.category), sortValue: (l) => label(l.category) },
  { header: 'Required', accessor: (l) => (l.required === null ? unknown() : `${l.required} ${l.unit}`), align: 'right', sortValue: (l) => l.required },
  { header: 'Confirmed', accessor: (l) => (l.confirmed === null ? unknown() : `${l.confirmed} ${l.unit}`), align: 'right', sortValue: (l) => l.confirmed },
  { header: 'Responsible', accessor: (l) => memberName(l.responsibleId), sortValue: (l) => memberName(l.responsibleId) },
  { header: 'Status', accessor: (l) => pill(l.status), sortValue: (l) => label(l.status) },
  {
    header: 'Estimate',
    sortValue: (l) => l.estimate?.amount,
    accessor: (l) => (l.estimate ? `${l.estimate.currency} ${l.estimate.amount.toLocaleString('en-GB')}` : unknown('None')),
    align: 'right',
  },
]

function ReadinessTab({ trip }: { trip: MissionTrip }) {
  return (
    <div className="space-y-6">
      <Table
        columns={[
          { header: 'Approval', accessor: (s) => <span className="font-medium">{label(s.category)}</span>, sortValue: (s) => label(s.category) },
          {
            header: `Revision ${trip.programmeRevision}`,
            sortValue: (s) => (s.current ? label(s.current.outcome) : null),
            accessor: (s) => (s.current ? pill(s.current.outcome) : unknown('Not yet reviewed')),
          },
          {
            header: 'By',
            sortValue: (s) => (s.current ? memberName(s.current.actorId) : null),
            accessor: (s) => (s.current ? `${memberName(s.current.actorId)}, ${formatDate(s.current.at)}` : unknown('—')),
          },
          {
            header: 'Earlier revision',
            sortValue: (s) => (s.stale ? label(s.stale.outcome) : null),
            accessor: (s) => (s.stale ? `${label(s.stale.outcome)} at revision ${s.stale.revision}` : unknown('None')),
          },
        ]}
        rows={approvalStatus(trip)}
        rowKey={(s) => s.category}
      />
      <InfoPanel title="How readiness is worked out">
        <p>
          Only approvals at the current programme revision count. A rejection blocks the trip; a missing or earlier approval needs review. A
          cancelled trip reads Cancelled, whatever its approvals say.
        </p>
      </InfoPanel>
    </div>
  )
}

const percent = (value: number | null) => (value === null ? '—' : `${Math.round(value * 100)}%`)

function Metrics({ trip }: { trip: MissionTrip }) {
  const delivered = visitsDelivered(trip)
  const days = studentDays(trip)
  const leaders = leaderCompletion(trip)
  const liveVisits = trip.schoolVisits.filter((v) => v.phase !== 'CANCELLED')
  const confirmed = liveVisits.filter((v) => v.confirmation === 'CONFIRMED').length
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <StatTile label="School visits delivered" value={delivered.visits} hint={`${delivered.schools} distinct schools`} icon={School} />
      <StatTile
        label="Visits confirmed"
        value={percent(ratio(confirmed, liveVisits.length))}
        hint={`${confirmed} of ${liveVisits.length} visits, cancelled left out`}
        icon={CalendarCheck}
      />
      <StatTile
        label="Retreat student-days"
        value={days.total ?? '—'}
        hint={`${days.recorded} of ${days.expected} daily counts recorded`}
        icon={Users}
      />
      <StatTile
        label="Leaders, all three days"
        value={`${leaders.allThreeDays} of ${leaders.leaders}`}
        hint={`${leaders.anyDayAdults} adults attended any day`}
        icon={UserCheck}
      />
    </div>
  )
}

const tabs = ['Plan', 'Team', 'School visits', 'Retreat', 'Logistics', 'Budget', 'Allocations', 'Readiness', 'Schedule'] as const

export function MissionWorkspace() {
  const { missionId = '' } = useParams()
  const [tab, setTab] = useState<string>('Plan')
  const navigate = useNavigate()
  const [editing, setEditing] = useState(false)
  const [archiving, setArchiving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const { notice, setNotice, act } = useRecordAction(
    'This mission trip changed since the page loaded. The page is now up to date, so try again.',
  )
  const { data: trip, isPending, isError } = useQuery({ queryKey: ['mission', missionId], queryFn: () => fetchMission(missionId) })

  if (isPending) return <p className="text-sm text-ink-soft">Loading mission trip…</p>
  if (isError) return <p className="text-sm text-danger">This mission trip could not be loaded. Try again shortly.</p>
  if (!trip) return <p className="text-sm text-ink-soft">No mission trip with this reference.</p>
  const tabItems = tabs.map((t) => ({
    value: t,
    label: t,
    count: t === 'Team' ? trip.participants.length : t === 'School visits' ? trip.schoolVisits.length : undefined,
  }))

  return (
    <div className="animate-content-in space-y-6">
      <Link to="/missions" className="inline-flex items-center gap-1.5 text-sm font-medium text-action">
        <ArrowLeft className="size-4" /> Mission trips
      </Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{trip.title}</h1>
          <EditedStamp record={trip} />
        </div>
        {!trip.archivedAt && (
          <div className="flex gap-2">
            <Button onClick={() => setEditing(true)}>
              <Pencil className="size-4" aria-hidden="true" />
              Edit
            </Button>
            <Button onClick={() => setArchiving(true)}>
              <Archive className="size-4" aria-hidden="true" />
              Archive
            </Button>
          </div>
        )}
      </div>
      {trip.archivedAt && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-warning/40 bg-warning/10 px-4 py-3">
          <p className="text-sm text-ink">
            Archived on {formatDate(trip.archivedAt.slice(0, 10))}. It is hidden from the mission trips list and counts, and
            cannot be changed until it is restored.
            {trip.archiveReason && ` Reason: ${trip.archiveReason}`}
          </p>
          <div className="flex gap-2">
            <Button
              onClick={() => act(() => restoreEvent(trip.id, trip.version), 'This mission trip is restored to the current list.')}
            >
              Restore
            </Button>
            <Button variant="danger" onClick={() => setDeleting(true)}>
              Delete
            </Button>
          </div>
        </div>
      )}
      <ActionNotice notice={notice} />
      <Metrics trip={trip} />
      <Tabs id="mission" items={tabItems} value={tab} onChange={setTab} />
      <TabPanel id="mission" items={tabItems} value={tab} className="space-y-6">
        {tab === 'Plan' && <PlanTab trip={trip} />}
        {tab === 'Team' && <Table columns={teamColumns} rows={trip.participants} rowKey={(p) => p.memberId} />}
        {tab === 'School visits' && (
          <SchoolVisitsTable trip={trip} act={act} columns={visitColumns} readOnly={Boolean(trip.archivedAt)} />
        )}
        {tab === 'Retreat' && !trip.archivedAt && !trip.retreat.length && <CreateRetreat trip={trip} act={act} />}
        {tab === 'Retreat' && (
          <RetreatTab
            trip={trip}
            onRecord={
              trip.archivedAt
                ? undefined
                : (change) =>
                    act(
                      () => recordSchoolDayCount(trip.id, trip.version, change, signedInUser),
                      `Counts saved for ${change.schoolName}, day ${change.dayNumber}. Plan approvals are unchanged.`,
                    )
            }
          />
        )}
        {tab === 'Logistics' && <Table columns={logisticsColumns} rows={trip.logistics} rowKey={(l) => l.id} />}
        {tab === 'Budget' && <EventBudget eventId={trip.id} readOnly={Boolean(trip.archivedAt)} />}
        {tab === 'Allocations' && <MissionAllocations eventId={trip.id} readOnly={Boolean(trip.archivedAt)} />}
        {tab === 'Readiness' && <ReadinessTab trip={trip} />}
        {tab === 'Schedule' && <ScheduleTab trip={trip} act={act} readOnly={Boolean(trip.archivedAt)} />}
      </TabPanel>

      {editing && (
        <MissionFormPanel
          trip={trip}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setEditing(false)
            setNotice({ tone: 'status', text: 'Your changes are saved.' })
          }}
        />
      )}

      <ArchiveRecordModal
        record={archiving ? { id: trip.id, name: trip.title } : null}
        onClose={() => setArchiving(false)}
        onConfirm={(_, reason) =>
          void act(() => archiveEvent(trip.id, trip.version, reason), `${trip.title} is archived.`, {
            run: (r) => restoreEvent(r.id, r.version),
            done: 'This mission trip is restored to the current list.',
          })
        }
      />

      <DeleteRecordModal
        record={deleting ? { id: trip.id, name: trip.title } : null}
        alsoRemoves={deleting ? eventFootprint(trip.id) : null}
        onClose={() => setDeleting(false)}
        onConfirm={async () => {
          const text = `${trip.title} is deleted.`
          if (await act(() => deleteEvent(trip.id, trip.version), text))
            navigate('/missions', { replace: true, state: { notice: { tone: 'status', text } } })
        }}
      />
    </div>
  )
}
