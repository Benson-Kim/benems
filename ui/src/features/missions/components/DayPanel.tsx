import { useState } from 'react'
import { Field as Fact } from '@/components/programme/Field'
import { count, date, stacked, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { RowAction } from '@/components/ui/RecordActions'
import { Table, type Column } from '@/components/ui/Table'
import type { DayAttendance, RetreatDay, RetreatSession, SchoolCount } from '../api/types'
import { useAttendance, useSchoolCounts, useSessions } from '../hooks/queries'
import { isClosed, label } from '../model/enums'
import { DAY_WORDS, loadFailure } from '../model/errors'
import { timesOf } from '../model/viewModels'
import { DayAttendanceDrawer } from './DayAttendanceDrawer'
import { CodePill, LoadFailure, LoadMore, SavedNote, SectionHeading } from './parts'
import { RetreatDayDrawer } from './RetreatDayDrawer'
import { SchoolCountDrawer } from './SchoolCountDrawer'
import { SessionFormDrawer } from './SessionFormDrawer'
import { VolunteerTable } from './VolunteersSection'

const sessionColumns: Column<RetreatSession>[] = [
  { header: 'Session', accessor: (s) => (s.objective ? stacked(s.title, s.objective) : <span className="font-medium">{s.title}</span>) },
  { header: 'Time', accessor: (s) => timesOf(s) ?? unknown('Not scheduled') },
  { header: 'Owner', accessor: (s) => s.owner_name || unknown('Nobody yet') },
  { header: 'State', accessor: (s) => <CodePill code={s.state} /> },
]

const attendanceColumns: Column<DayAttendance>[] = [
  { header: 'Adult', accessor: (a) => <span className="font-medium">{a.member_name}</span> },
  { header: 'Group', accessor: (a) => label(a.group) },
  { header: 'Attendance', accessor: (a) => <CodePill code={a.attendance} /> },
]

const countColumns: Column<SchoolCount>[] = [
  { header: 'School', accessor: (c) => <span className="font-medium">{c.school_name}</span> },
  { header: 'Planned', align: 'right', accessor: (c) => count(c.planned_count) },
  { header: 'Actual', align: 'right', accessor: (c) => count(c.actual_count) },
  { header: 'Keeps the list', accessor: (c) => c.custodian_name || unknown('Nobody yet') },
  { header: 'Roster reference', accessor: (c) => c.roster_reference || unknown('None yet') },
]

function Sessions({ day, mayPlan }: Readonly<{ day: RetreatDay; mayPlan: boolean }>) {
  const { sessions, isPending, isError, isFetching, refetch } = useSessions([day.id])
  const [openId, setOpenId] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const session = sessions.find((one) => one.id === openId) ?? null
  const actions: Column<RetreatSession> = {
    header: 'Actions',
    accessor: (s) => mayPlan && s.can_edit && <RowAction label="Edit" onClick={() => setOpenId(s.id)} />,
  }
  return (
    <section aria-label="Sessions" className="space-y-4">
      <SectionHeading title="Sessions">{mayPlan && day.state !== 'CANCELLED' && <Button onClick={() => setOpenId('new')}>Add session</Button>}</SectionHeading>
      <SavedNote message={note} />
      {isError ? (
        <LoadFailure message="The sessions could not be loaded. Try again shortly." retry={refetch} busy={isFetching} />
      ) : (
        <Table
          columns={mayPlan ? [...sessionColumns, actions] : sessionColumns}
          rows={sessions}
          rowKey={(s) => s.id}
          loading={isPending}
          emptyMessage="No sessions on this day yet."
        />
      )}
      {(openId === 'new' || session) && (
        <SessionFormDrawer
          key={openId}
          dayId={day.id}
          session={session}
          onClose={() => setOpenId(null)}
          onSaved={(saved) => {
            setOpenId(null)
            setNote(`${saved.title} is saved.`)
          }}
        />
      )}
    </section>
  )
}

function AdultAttendance({ day, mayRecord }: Readonly<{ day: RetreatDay; mayRecord: boolean }>) {
  const { list, rows } = useAttendance(day.id)
  const [isRecording, setIsRecording] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  return (
    <section aria-label="Adult attendance" className="space-y-4">
      <SectionHeading title="Adult attendance">
        {mayRecord && rows.length > 0 && <Button onClick={() => setIsRecording(true)}>Record attendance</Button>}
      </SectionHeading>
      <SavedNote message={note} />
      {list.isError ? (
        <LoadFailure message={loadFailure(list.error, 'The attendance list', DAY_WORDS)} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table
            columns={attendanceColumns}
            rows={rows}
            rowKey={(a) => a.participation_id}
            loading={list.isPending}
            emptyMessage="Nobody has been added to the retreat yet."
          />
          <LoadMore list={list} what="people" />
        </>
      )}
      {isRecording && (
        <DayAttendanceDrawer
          day={day}
          onClose={() => setIsRecording(false)}
          onSaved={(saved) => {
            setIsRecording(false)
            setNote(`Attendance is saved for ${saved === 1 ? 'one person' : `${saved} people`}.`)
          }}
        />
      )}
    </section>
  )
}

function StudentCounts({ day, mayPlan, mayRecord }: Readonly<{ day: RetreatDay; mayPlan: boolean; mayRecord: boolean }>) {
  const { list, rows } = useSchoolCounts(day.id)
  const [openId, setOpenId] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const row = rows.find((one) => one.id === openId) ?? null
  const actions: Column<SchoolCount> = { header: 'Actions', accessor: (c) => <RowAction label="Record" onClick={() => setOpenId(c.id)} /> }
  return (
    <section aria-label="Student counts" className="space-y-4">
      <SectionHeading title="Student counts">{mayPlan && <Button onClick={() => setOpenId('new')}>Add school</Button>}</SectionHeading>
      <SavedNote message={note} />
      {list.isError ? (
        <LoadFailure message={loadFailure(list.error, 'The student counts', DAY_WORDS)} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table
            columns={mayPlan || mayRecord ? [...countColumns, actions] : countColumns}
            rows={rows}
            rowKey={(c) => c.id}
            loading={list.isPending}
            emptyMessage="No school is counted on this day yet."
          />
          <LoadMore list={list} what="schools" />
        </>
      )}
      {(openId === 'new' || row) && (
        <SchoolCountDrawer
          key={openId}
          day={day}
          count={row}
          mayPlan={mayPlan}
          mayRecord={mayRecord}
          onClose={() => setOpenId(null)}
          onSaved={(saved) => {
            setOpenId(null)
            setNote(`The counts for ${saved.school_name} are saved.`)
          }}
        />
      )}
      <InfoPanel title="Student counts only">
        <p>Students appear only as a number for each school and day. Their names stay on the school’s own list, with the adult who keeps it.</p>
      </InfoPanel>
    </section>
  )
}

/** One day of a retreat: its sessions, who came, and how many students each school brought. */
export function DayPanel({ day }: Readonly<{ day: RetreatDay }>) {
  const [isEditing, setIsEditing] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const isOpen = !isClosed(day.retreat.phase) && day.state !== 'COMPLETED'
  const mayRecord = day.can_record && day.retreat.phase !== 'CANCELLED' && day.state !== 'CANCELLED'
  return (
    <div className="space-y-6">
      <SectionHeading title={`Day ${day.day_number}`}>{day.can_edit && isOpen && <Button onClick={() => setIsEditing(true)}>Edit day</Button>}</SectionHeading>
      <SavedNote message={note} />
      <dl className="grid gap-4 rounded-xl border border-line bg-surface p-4 sm:grid-cols-3">
        <Fact name="Date">{date(day.local_date)}</Fact>
        <Fact name="Venue">{day.venue || unknown('Not set')}</Fact>
        <Fact name="State">
          <CodePill code={day.state} />
        </Fact>
      </dl>
      <Sessions day={day} mayPlan={day.can_edit && isOpen} />
      <section aria-label="Volunteers on this day" className="space-y-4">
        <SectionHeading title="Volunteers on this day" />
        <VolunteerTable eventId={day.retreat.id} dayId={day.id} />
      </section>
      <AdultAttendance day={day} mayRecord={mayRecord} />
      <StudentCounts day={day} mayPlan={day.can_plan_counts && isOpen} mayRecord={mayRecord} />
      {isEditing && (
        <RetreatDayDrawer
          day={day}
          onClose={() => setIsEditing(false)}
          onSaved={() => {
            setIsEditing(false)
            setNote('The day is saved.')
          }}
        />
      )}
    </div>
  )
}
