import { useState } from 'react'
import { TextArea } from '@/components/ui/TextArea'
import { MemberSearch, MemberSelect, useMemberChoices, type MemberChoiceList } from '@/features/teams'
import { changesOf } from '@/lib/records/drafts'
import type { Mission, MissionChanges, MissionInput } from '../api/types'
import { useDraft } from '../hooks/useDraft'
import { useMissionMutations } from '../hooks/useMissionMutations'
import { cleaned, fieldLabels, missionDraft } from '../model/drafts'
import { missionProblem, tripDatesProblem, yearOfCode, MAX_EDITION, MAX_OUTCOME, MAX_TITLE, MAX_VENUE } from '../model/validation'
import { isMovable } from '../model/viewModels'
import { FormDrawer } from './FormDrawer'
import { DateInput, Field, TextField } from './parts'

type Shared = Omit<MissionChanges, 'outcome'>

interface FieldsProps {
  draft: Shared
  trip: Mission | null
  choices: MemberChoiceList
  set: (change: Partial<Shared>) => void
}

function TripFields({ draft, trip, choices, set }: Readonly<FieldsProps>) {
  const areDatesFixed = trip !== null && !isMovable(trip)
  return (
    <>
      <TextField label={fieldLabels.title} value={draft.title} maxLength={MAX_TITLE} onChange={(title) => set({ title })} />
      <TextField label={fieldLabels.cycle_label} value={draft.cycle_label} maxLength={MAX_EDITION} placeholder="2028 cycle" onChange={(cycle_label) => set({ cycle_label })} />
      <div className="grid gap-4 sm:grid-cols-2">
        <DateInput label="Arrival" value={draft.starts_on} disabled={areDatesFixed} onChange={(starts_on) => set({ starts_on })} />
        <DateInput label="Departure" value={draft.ends_on} disabled={areDatesFixed} onChange={(ends_on) => set({ ends_on })} />
      </div>
      <TextField label="Base" value={draft.venue} maxLength={MAX_VENUE} onChange={(venue) => set({ venue })} />
      <MemberSearch choices={choices} />
      <MemberSelect
        label={fieldLabels.kenya_coordinator_id}
        choices={choices}
        none="Nobody yet"
        value={draft.kenya_coordinator_id ?? ''}
        chosenName={trip?.kenya_coordinator_name}
        onChange={(id) => set({ kenya_coordinator_id: id || null })}
      />
      <MemberSelect
        label={fieldLabels.us_liaison_id}
        choices={choices}
        none="Nobody yet"
        value={draft.us_liaison_id ?? ''}
        chosenName={trip?.us_liaison_name}
        onChange={(id) => set({ us_liaison_id: id || null })}
      />
      <MemberSelect
        label={fieldLabels.owner_id}
        choices={choices}
        none="Nobody yet"
        value={draft.owner_id ?? ''}
        chosenName={trip?.owner_name}
        onChange={(id) => set({ owner_id: id || null })}
      />
    </>
  )
}

interface Props {
  /** Null plans a new trip. */
  trip: Mission | null
  onClose: () => void
  onSaved: (saved: Mission) => void
}

const NEW_TRIP: MissionInput = {
  title: '',
  occurrence_code: '',
  cycle_label: '',
  cycle_year: 0,
  owner_id: null,
  us_liaison_id: null,
  kenya_coordinator_id: null,
  starts_on: null,
  ends_on: null,
  venue: '',
}

function NewTripDrawer({ onClose, onSaved }: Readonly<Omit<Props, 'trip'>>) {
  const { form, create } = useMissionMutations()
  const choices = useMemberChoices()
  const [draft, setDraft] = useState(NEW_TRIP)
  const set = (change: Partial<MissionInput>) => setDraft((current) => ({ ...current, ...change }))

  const submit = () => {
    const input = { ...cleaned(draft), cycle_year: yearOfCode(draft.occurrence_code.trim()) ?? 0 }
    const problem = missionProblem(input)
    if (problem) return form.refuse(problem)
    create(input, onSaved)
  }

  return (
    <FormDrawer
      title="New mission trip"
      subtitle="There is one trip per year. Its visits, retreat and logistics are added on its own page."
      submitLabel="Add mission trip"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <TextField
        label="Occurrence code, with the year of the cycle"
        value={draft.occurrence_code}
        maxLength={22}
        placeholder="MT-2028"
        onChange={(code) => set({ occurrence_code: code.toUpperCase() })}
      />
      <TripFields draft={draft} trip={null} choices={choices} set={set} />
    </FormDrawer>
  )
}

function EditTripDrawer({ trip, onClose, onSaved }: Readonly<Props & { trip: Mission }>) {
  const { form, update } = useMissionMutations()
  const choices = useMemberChoices()
  const edit = useDraft(trip, missionDraft)
  const isOver = trip.phase === 'COMPLETED'

  const submit = () => {
    const input = cleaned(edit.draft)
    if (!isOver) {
      const problem = (!input.title && 'Enter a title for the mission trip.') || (!input.cycle_label && 'Enter the cycle, for example 2028 cycle.') || tripDatesProblem(input)
      if (problem) return form.refuse(problem)
    }
    const changes = changesOf(edit.base, input)
    if (Object.keys(changes).length === 0) return onClose()
    update({ id: trip.id, version: edit.version }, changes, onSaved)
  }

  return (
    <FormDrawer
      title={isOver ? `Outcome of ${trip.title}` : `Edit ${trip.title}`}
      subtitle={isOver ? undefined : 'Changing the dates or the base starts a new revision, so the plan needs approval again.'}
      submitLabel="Save changes"
      form={form}
      edit={edit}
      onSubmit={submit}
      onClose={onClose}
    >
      {!isOver && <TripFields draft={edit.draft} trip={trip} choices={choices} set={edit.set} />}
      <Field label={fieldLabels.outcome}>
        <TextArea rows={4} maxLength={MAX_OUTCOME} value={edit.draft.outcome} onChange={(e) => edit.set({ outcome: e.target.value })} />
      </Field>
    </FormDrawer>
  )
}

export function MissionFormDrawer({ trip, ...rest }: Readonly<Props>) {
  return trip ? <EditTripDrawer trip={trip} {...rest} /> : <NewTripDrawer {...rest} />
}
