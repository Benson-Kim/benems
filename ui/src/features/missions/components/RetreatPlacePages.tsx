import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { Field as Fact } from '@/components/programme/Field'
import { date, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import type { RetreatHeading, RetreatSession } from '../api/types'
import { useRetreatDay, useSession } from '../hooks/queries'
import { isClosed } from '../model/enums'
import { DAY_WORDS, SESSION_WORDS } from '../model/errors'
import { calledOff, datesOf, timesOf } from '../model/viewModels'
import { DayPanel } from './DayPanel'
import { RecordPage } from './PageFrame'
import { CodePill, SavedNote } from './parts'
import { SessionFormDrawer } from './SessionFormDrawer'

const EVENTS = { to: '/events', label: 'Events' }

function RetreatName({ retreat }: Readonly<{ retreat: RetreatHeading }>) {
  return <p className="text-sm text-ink-soft">{[retreat.title, datesOf(retreat)].filter(Boolean).join(', ')}</p>
}

/** One day on its own, also for somebody who was given only this day. */
export function RetreatDayPage() {
  const { dayId = '' } = useParams()
  return (
    <RecordPage query={useRetreatDay(dayId.trim())} back={EVENTS} what="The retreat day" words={DAY_WORDS}>
      {(day) => (
        <>
          <div className="space-y-1">
            <h1 className="text-2xl font-bold text-ink">Retreat day {day.day_number}</h1>
            <RetreatName retreat={day.retreat} />
          </div>
          <DayPanel key={day.id} day={day} />
        </>
      )}
    </RecordPage>
  )
}

function SessionContent({ session }: Readonly<{ session: RetreatSession }>) {
  const [isEditing, setIsEditing] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const reason = calledOff(session)
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 className="text-2xl font-bold text-ink">{session.title}</h1>
          <RetreatName retreat={session.retreat} />
        </div>
        {session.can_edit && !isClosed(session.retreat.phase) && <Button onClick={() => setIsEditing(true)}>Edit</Button>}
      </div>
      <SavedNote message={note} />
      {reason && <p className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">{reason}</p>}
      <dl className="grid gap-4 rounded-xl border border-line bg-surface p-4 sm:grid-cols-2 lg:grid-cols-4">
        <Fact name="Day">Day {session.day.day_number}</Fact>
        <Fact name="Date">{date(session.day.local_date)}</Fact>
        <Fact name="Time">{timesOf(session) ?? unknown('Not scheduled')}</Fact>
        <Fact name="Venue">{session.day.venue || unknown('Not set')}</Fact>
        <Fact name="Owner">{session.owner_name || unknown('Nobody yet')}</Fact>
        <Fact name="State">
          <CodePill code={reason ? 'CANCELLED' : session.state} />
        </Fact>
        {session.objective && (
          <div className="sm:col-span-2 lg:col-span-4">
            <Fact name="Objective">
              <span className="whitespace-pre-wrap">{session.objective}</span>
            </Fact>
          </div>
        )}
      </dl>
      {isEditing && (
        <SessionFormDrawer
          dayId={session.day.id}
          session={session}
          onClose={() => setIsEditing(false)}
          onSaved={() => {
            setIsEditing(false)
            setNote('The session is saved.')
          }}
        />
      )}
    </>
  )
}

export function RetreatSessionPage() {
  const { sessionId = '' } = useParams()
  return (
    <RecordPage query={useSession(sessionId.trim())} back={EVENTS} what="The session" words={SESSION_WORDS}>
      {(session) => <SessionContent key={session.id} session={session} />}
    </RecordPage>
  )
}
