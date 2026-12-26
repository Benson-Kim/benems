import { useId, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
import type { ProgrammeEvent, RetreatDay } from '../api/types'
import { useEvent, useRetreatDays, useSessions } from '../hooks/queries'
import { label, phaseTone } from '../model/enums'
import { EVENT_WORDS, loadFailure } from '../model/errors'
import { canChange, datesOf } from '../model/viewModels'
import { DayPanel } from './DayPanel'
import { EventActions } from './EventActions'
import { EventFormDrawer } from './EventFormDrawer'
import { LoadFailure, SavedNote, SectionHeading } from './parts'
import { PeopleSection } from './PeopleSection'
import { VolunteersSection } from './VolunteersSection'

function Days({ days }: Readonly<{ days: readonly RetreatDay[] }>) {
  const tabsId = useId()
  const [chosen, setChosen] = useState('')
  const items = days.map((day) => ({ value: day.id, label: `Day ${day.day_number}` }))
  const day = days.find((one) => one.id === chosen) ?? days[0]
  if (!day) return null
  return (
    <div className="space-y-4">
      <Tabs id={tabsId} aria-label="Retreat days" items={items} value={day.id} onChange={setChosen} />
      <TabPanel id={tabsId} items={items} value={day.id}>
        <DayPanel key={day.id} day={day} />
      </TabPanel>
    </div>
  )
}

/** The retreat of a trip: its three days, and the adults and volunteers of the whole of it. */
export function RetreatSection({ retreat }: Readonly<{ retreat: ProgrammeEvent }>) {
  const { query, days } = useRetreatDays(retreat.id)
  const { sessions } = useSessions(days.map((day) => day.id))
  return (
    <div className="space-y-8">
      {query.isError ? (
        <LoadFailure message={loadFailure(query.error, 'The retreat days', EVENT_WORDS)} retry={query.refetch} busy={query.isFetching} />
      ) : (
        <Days days={days} />
      )}
      <PeopleSection event={retreat} title="Adults at the retreat" />
      <VolunteersSection event={retreat} days={days} sessions={sessions} />
    </div>
  )
}

/** The retreat as it appears on the page of its trip. */
export function RetreatOfTrip({ retreatId }: Readonly<{ retreatId: string }>) {
  const { data: retreat, isPending, isError, error, refetch, isFetching } = useEvent(retreatId)
  const [note, setNote] = useState<string | null>(null)
  const [isEditing, setIsEditing] = useState(false)
  if (isPending) return <p className="text-sm text-ink-soft">Loading the retreat…</p>
  if (isError) return <LoadFailure message={loadFailure(error, 'The retreat', EVENT_WORDS)} retry={refetch} busy={isFetching} />
  return (
    <div className="space-y-6">
      <SectionHeading title={[retreat.title, datesOf(retreat)].filter(Boolean).join(', ')}>
        <EventActions event={retreat} onDone={setNote}>
          {canChange(retreat) && <Button onClick={() => setIsEditing(true)}>Edit</Button>}
        </EventActions>
      </SectionHeading>
      <StatusPill label={label(retreat.phase)} tone={phaseTone[retreat.phase]} />
      <SavedNote message={note} />
      <RetreatSection retreat={retreat} />
      {isEditing && (
        <EventFormDrawer
          event={retreat}
          onClose={() => setIsEditing(false)}
          onSaved={() => {
            setIsEditing(false)
            setNote('The retreat is saved.')
          }}
        />
      )}
    </div>
  )
}
