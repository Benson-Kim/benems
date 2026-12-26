import { useState } from 'react'
import { Navigate, useParams } from 'react-router-dom'
import { Field as Fact } from '@/components/programme/Field'
import { count, date, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { EventBudget } from '@/features/finance'
import type { ProgrammeEvent } from '../api/types'
import { useEvent, useVisit } from '../hooks/queries'
import { label, phaseTone } from '../model/enums'
import { EVENT_WORDS, loadFailure, VISIT_WORDS } from '../model/errors'
import { canChange, canRecord, hrefOf } from '../model/viewModels'
import { EventActions } from './EventActions'
import { EventFormDrawer } from './EventFormDrawer'
import { LogisticsSection } from './LogisticsSection'
import { ArchivedNote, RecordPage } from './PageFrame'
import { CodePill, LoadFailure, SavedNote, SectionHeading } from './parts'
import { PeopleSection } from './PeopleSection'
import { RetreatSection } from './RetreatSection'
import { SchoolVisitDrawer } from './SchoolVisitDrawer'
import { VolunteersSection } from './VolunteersSection'

function EventFacts({ event }: Readonly<{ event: ProgrammeEvent }>) {
  return (
    <dl className="grid gap-4 rounded-xl border border-line bg-surface p-4 sm:grid-cols-2 lg:grid-cols-4">
      <Fact name="Type">{label(event.type)}</Fact>
      <Fact name="First day">{date(event.starts_on)}</Fact>
      <Fact name="Last day">{date(event.ends_on)}</Fact>
      <Fact name="Start time">{event.local_time ? event.local_time.slice(0, 5) : unknown('Not set')}</Fact>
      <Fact name="Venue">{event.venue || unknown('Not set')}</Fact>
      <Fact name="Owner">{event.owner_name || unknown('Nobody yet')}</Fact>
      <Fact name="Edition">{event.edition || unknown('Not set')}</Fact>
      <Fact name="Date it took place">{date(event.actual_date)}</Fact>
      {event.outcome && (
        <div className="sm:col-span-2 lg:col-span-4">
          <Fact name="Outcome">
            <span className="whitespace-pre-wrap">{event.outcome}</span>
          </Fact>
        </div>
      )}
    </dl>
  )
}

function VisitSection({ visitId, onSaved }: Readonly<{ visitId: string; onSaved: (note: string) => void }>) {
  const { data: visit, isPending, error, refetch, isFetching } = useVisit(visitId)
  const [isEditing, setIsEditing] = useState(false)
  if (isPending) return <p className="text-sm text-ink-soft">Loading the visit…</p>
  if (!visit) return <LoadFailure message={loadFailure(error, 'The visit', VISIT_WORDS)} retry={refetch} busy={isFetching} />
  return (
    <section aria-label="School" className="space-y-4">
      <SectionHeading title={visit.school_name}>
        {(canChange(visit) || canRecord(visit)) && <Button onClick={() => setIsEditing(true)}>Edit the visit</Button>}
      </SectionHeading>
      <dl className="grid gap-4 rounded-xl border border-line bg-surface p-4 sm:grid-cols-2 lg:grid-cols-4">
        <Fact name="Confirmation">
          <CodePill code={visit.confirmation} />
        </Fact>
        <Fact name="Confirmation reference">{visit.confirmation_reference || unknown('None yet')}</Fact>
        <Fact name="Planned students">{count(visit.planned_count)}</Fact>
        <Fact name="Actual students">{count(visit.actual_count)}</Fact>
        <Fact name="Our contact">{visit.contact_name || unknown('Nobody yet')}</Fact>
      </dl>
      {isEditing && (
        <SchoolVisitDrawer
          row={visit}
          onClose={() => setIsEditing(false)}
          onSaved={(saved) => {
            setIsEditing(false)
            onSaved(`The visit to ${saved.school_name} is saved.`)
          }}
        />
      )}
    </section>
  )
}

function EventContent({ event }: Readonly<{ event: ProgrammeEvent }>) {
  const [isEditing, setIsEditing] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const isVisit = event.type === 'SCHOOL_VISIT'
  const mayEdit = canChange(event) || (event.can_edit && !event.archived_at && event.phase === 'COMPLETED')
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-2">
          <h1 className="text-2xl font-bold text-ink">{event.title}</h1>
          <StatusPill label={label(event.phase)} tone={phaseTone[event.phase]} />
        </div>
        <EventActions event={event} onDone={setNote}>
          {mayEdit && <Button onClick={() => setIsEditing(true)}>{canChange(event) ? 'Edit' : 'Record the outcome'}</Button>}
        </EventActions>
      </div>
      <ArchivedNote event={event} />
      <SavedNote message={note} />
      <EventFacts event={event} />
      {isVisit && <VisitSection visitId={event.id} onSaved={setNote} />}
      {event.type === 'RETREAT' ? (
        <RetreatSection retreat={event} />
      ) : (
        <>
          <PeopleSection event={event} />
          <VolunteersSection event={event} />
        </>
      )}
      <LogisticsSection event={event} />
      {!event.parent_event_id && <EventBudget key={event.id} eventId={event.id} readOnly={Boolean(event.archived_at)} />}
      {isEditing && (
        <EventFormDrawer
          event={event}
          onClose={() => setIsEditing(false)}
          onSaved={() => {
            setIsEditing(false)
            setNote('Your changes are saved.')
          }}
        />
      )}
    </>
  )
}

export function EventPage() {
  const { eventId = '' } = useParams()
  return (
    <RecordPage query={useEvent(eventId.trim())} back={{ to: '/events', label: 'Events' }} what="The event" words={EVENT_WORDS}>
      {(event) => (event.type === 'MISSION_TRIP' ? <Navigate to={hrefOf(event)} replace /> : <EventContent key={event.id} event={event} />)}
    </RecordPage>
  )
}
