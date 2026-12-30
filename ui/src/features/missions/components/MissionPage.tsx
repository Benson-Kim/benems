import { useId, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { Field as Fact } from '@/components/programme/Field'
import { date, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
import { EventBudget, MissionAllocations } from '@/features/finance'
import { formatDate } from '@/lib/dates'
import type { Mission } from '../api/types'
import { useMission } from '../hooks/queries'
import { label, phaseTone, readinessTone } from '../model/enums'
import { TRIP_WORDS } from '../model/errors'
import { missionViewLink, missionViewOf, type MissionView } from '../model/filters'
import { canChange, completableFrom, isMovable } from '../model/viewModels'
import { ActivitiesTable } from './ActivitiesTable'
import { ApprovalsTab } from './ApprovalsTab'
import { CreateRetreatModal } from './CreateRetreatModal'
import { EventActions } from './EventActions'
import { LogisticsSection } from './LogisticsSection'
import { MissionFormDrawer } from './MissionFormDrawer'
import { PacksTab } from './PacksTab'
import { ArchivedNote, RecordPage } from './PageFrame'
import { SavedNote } from './parts'
import { PeopleSection } from './PeopleSection'
import { RetreatOfTrip } from './RetreatSection'
import { ScheduleTab } from './ScheduleTab'
import { VisitsTab } from './VisitsTab'
import { VolunteersSection } from './VolunteersSection'

const VIEW_LABELS: Record<MissionView, string> = {
  plan: 'Plan',
  team: 'Team',
  visits: 'School visits',
  retreat: 'Retreat',
  logistics: 'Logistics',
  budget: 'Budget',
  allocations: 'Allocations',
  approvals: 'Approvals',
  schedule: 'Schedule',
  packs: 'Operations pack',
}

/** Someone given the trip alone does not see what is planned under it. */
const viewsFor = (trip: Mission): MissionView[] => {
  if (!trip.plan) return ['plan', 'team', 'logistics', 'budget', 'allocations']
  const views: MissionView[] = ['plan', 'team', 'visits', 'retreat', 'logistics', 'budget', 'allocations', 'approvals', 'schedule']
  return trip.can_export ? [...views, 'packs'] : views
}

function TripFacts({ trip }: Readonly<{ trip: Mission }>) {
  return (
    <dl className="grid gap-4 rounded-xl border border-line bg-surface p-4 sm:grid-cols-2 lg:grid-cols-4">
      <Fact name="Occurrence code">{trip.occurrence_code}</Fact>
      <Fact name="Cycle">{trip.cycle_label}</Fact>
      <Fact name="Arrival">{date(trip.starts_on)}</Fact>
      <Fact name="Departure">{date(trip.ends_on)}</Fact>
      <Fact name="Base">{trip.venue || unknown('Not set')}</Fact>
      <Fact name="US liaison">{trip.us_liaison_name || unknown('Nobody yet')}</Fact>
      <Fact name="Kenya coordinator">{trip.kenya_coordinator_name || unknown('Nobody yet')}</Fact>
      <Fact name="Revision">{trip.programme_revision}</Fact>
      {trip.outcome && (
        <div className="sm:col-span-2 lg:col-span-4">
          <Fact name="Outcome">
            <span className="whitespace-pre-wrap">{trip.outcome}</span>
          </Fact>
        </div>
      )}
    </dl>
  )
}

function RetreatTab({ trip, onCreated }: Readonly<{ trip: Mission; onCreated: () => void }>) {
  const [isCreating, setIsCreating] = useState(false)
  if (trip.plan?.retreat_id) return <RetreatOfTrip retreatId={trip.plan.retreat_id} />
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-soft">No retreat is planned for this trip yet.</p>
      {trip.can_reschedule && isMovable(trip) && (
        <Button variant="primary" onClick={() => setIsCreating(true)}>
          Plan the retreat
        </Button>
      )}
      {isCreating && (
        <CreateRetreatModal
          trip={trip}
          onClose={() => setIsCreating(false)}
          onCreated={() => {
            setIsCreating(false)
            onCreated()
          }}
        />
      )}
    </div>
  )
}

function MissionContent({ trip }: Readonly<{ trip: Mission }>) {
  const tabsId = useId()
  const [params, setParams] = useSearchParams()
  const [isEditing, setIsEditing] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const views = viewsFor(trip)
  const chosen = missionViewOf(params)
  const view = views.includes(chosen) ? chosen : 'plan'
  const items = views.map((value) => ({ value, label: VIEW_LABELS[value] }))
  const { plan } = trip
  const completableOn = completableFrom(trip)
  const mayEdit = canChange(trip) || (trip.can_edit && !trip.archived_at && trip.phase === 'COMPLETED')

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-2">
          <h1 className="text-2xl font-bold text-ink">{trip.title}</h1>
          <span className="flex flex-wrap gap-2">
            <StatusPill label={label(trip.phase)} tone={phaseTone[trip.phase]} />
            {plan && <StatusPill label={label(plan.readiness)} tone={readinessTone[plan.readiness]} />}
          </span>
        </div>
        <EventActions event={trip} unmet={plan?.unmet} onDone={setNote}>
          {mayEdit && <Button onClick={() => setIsEditing(true)}>{canChange(trip) ? 'Edit' : 'Record the outcome'}</Button>}
        </EventActions>
      </div>
      <ArchivedNote event={trip} />
      {completableOn && <p className="text-sm text-ink-soft">This trip can be completed from {formatDate(completableOn)}, its last day.</p>}
      <SavedNote message={note} />
      <Tabs id={tabsId} aria-label="Mission sections" items={items} value={view} onChange={(next) => setParams(missionViewLink(next as MissionView), { replace: true })} />
      <TabPanel id={tabsId} items={items} value={view} className="space-y-6">
        {view === 'plan' && (
          <>
            <TripFacts trip={trip} />
            {plan && <ActivitiesTable trip={trip} />}
          </>
        )}
        {view === 'team' && (
          <div className="space-y-8">
            <PeopleSection event={trip} title="Travelling party" />
            <VolunteersSection event={trip} />
          </div>
        )}
        {view === 'visits' && <VisitsTab trip={trip} />}
        {view === 'retreat' && <RetreatTab trip={trip} onCreated={() => setNote('The retreat and its three days are planned.')} />}
        {view === 'logistics' && <LogisticsSection event={trip} />}
        {view === 'budget' && <EventBudget key={trip.id} eventId={trip.id} readOnly={Boolean(trip.archived_at)} />}
        {view === 'allocations' && <MissionAllocations key={trip.id} eventId={trip.id} readOnly={Boolean(trip.archived_at)} />}
        {view === 'approvals' && plan && <ApprovalsTab trip={trip} plan={plan} />}
        {view === 'schedule' && <ScheduleTab trip={trip} />}
        {view === 'packs' && <PacksTab trip={trip} />}
      </TabPanel>
      {isEditing && (
        <MissionFormDrawer
          trip={trip}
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

export function MissionPage() {
  const { missionId = '' } = useParams()
  return (
    <RecordPage query={useMission(missionId.trim())} back={{ to: '/missions', label: 'Mission trips' }} what="The mission trip" words={TRIP_WORDS}>
      {(trip) => <MissionContent key={trip.id} trip={trip} />}
    </RecordPage>
  )
}
