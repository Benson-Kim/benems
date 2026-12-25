import { useState } from 'react'
import { TextArea } from '@/components/ui/TextArea'
import { MemberSearch, MemberSelect, useMemberChoices } from '@/features/teams'
import { changesOf } from '@/lib/records/drafts'
import type { EventChanges, EventInput, ProgrammeEvent } from '../api/types'
import { useDraft } from '../hooks/useDraft'
import { useEventMutations } from '../hooks/useEventMutations'
import { cleaned, eventDraft, fieldLabels } from '../model/drafts'
import { PLAIN_EVENT_TYPES } from '../model/enums'
import { eventProblem, MAX_EDITION, MAX_OUTCOME, MAX_TITLE, MAX_VENUE } from '../model/validation'
import { isMovable } from '../model/viewModels'
import { FormDrawer } from './FormDrawer'
import { CodeSelect, DateInput, Field, TextField, TimeInput } from './parts'

interface FieldsProps {
  draft: EventChanges | EventInput
  event: ProgrammeEvent | null
  set: (change: Partial<EventChanges>) => void
}

function EventFields({ draft, event, set }: Readonly<FieldsProps>) {
  const choices = useMemberChoices()
  const areDatesFixed = event !== null && !isMovable(event)
  return (
    <>
      <TextField label={fieldLabels.title} value={draft.title} maxLength={MAX_TITLE} onChange={(title) => set({ title })} />
      <TextField label={fieldLabels.edition} value={draft.edition} maxLength={MAX_EDITION} onChange={(edition) => set({ edition })} />
      {event?.type === 'RETREAT' ? (
        <p className="text-sm text-ink-soft">A retreat takes its dates from its three days. Move them from the trip’s schedule.</p>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          <DateInput label={fieldLabels.starts_on} value={draft.starts_on} disabled={areDatesFixed} onChange={(starts_on) => set({ starts_on })} />
          <DateInput label={fieldLabels.ends_on} value={draft.ends_on} disabled={areDatesFixed} onChange={(ends_on) => set({ ends_on })} />
          <TimeInput label={fieldLabels.local_time} value={draft.local_time} disabled={areDatesFixed} onChange={(local_time) => set({ local_time })} />
        </div>
      )}
      <TextField label={fieldLabels.venue} value={draft.venue} maxLength={MAX_VENUE} onChange={(venue) => set({ venue })} />
      <MemberSearch choices={choices} />
      <MemberSelect
        label={fieldLabels.owner_id}
        choices={choices}
        none="Nobody yet"
        value={draft.owner_id ?? ''}
        chosenName={event?.owner_name}
        onChange={(id) => set({ owner_id: id || null })}
      />
    </>
  )
}

interface Props {
  /** Null adds a new event. */
  event: ProgrammeEvent | null
  /** The mission trip a new event belongs to. */
  parent?: { id: string; title: string }
  onClose: () => void
  onSaved: (saved: ProgrammeEvent) => void
}

function NewEventDrawer({ parent, onClose, onSaved }: Readonly<Omit<Props, 'event'>>) {
  const { form, create } = useEventMutations()
  const [draft, setDraft] = useState<EventInput>(() => {
    const { title, edition, owner_id, starts_on, ends_on, local_time, time_zone, venue } = eventDraft(null)
    return { title, edition, owner_id, starts_on, ends_on, local_time, time_zone, venue, type: 'OTHER', parent_event_id: parent?.id ?? null }
  })

  const submit = () => {
    const input = cleaned(draft)
    const problem = eventProblem(input)
    if (problem) return form.refuse(problem)
    create(input, onSaved)
  }

  return (
    <FormDrawer
      title={parent ? 'New activity' : 'New event'}
      subtitle={parent ? `Part of ${parent.title}. It must fall within the trip.` : 'Mission trips have their own form on the Mission trips page.'}
      submitLabel={parent ? 'Add activity' : 'Add event'}
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <CodeSelect label={fieldLabels.type} value={draft.type} options={PLAIN_EVENT_TYPES} onChange={(type) => setDraft((current) => ({ ...current, type }))} />
      <EventFields draft={draft} event={null} set={(change) => setDraft((current) => ({ ...current, ...change }))} />
    </FormDrawer>
  )
}

function EditEventDrawer({ event, onClose, onSaved }: Readonly<Props & { event: ProgrammeEvent }>) {
  const { form, update } = useEventMutations()
  const edit = useDraft(event, eventDraft)
  const isOver = event.phase === 'COMPLETED'

  const submit = () => {
    const input = cleaned(edit.draft)
    const problem = eventProblem(input)
    if (problem) return form.refuse(problem)
    const changes = changesOf(edit.base, input)
    if (Object.keys(changes).length === 0) return onClose()
    update({ id: event.id, version: edit.version }, changes, onSaved)
  }

  return (
    <FormDrawer
      title={isOver ? `Outcome of ${event.title}` : `Edit ${event.title}`}
      subtitle={event.parent_event_id && !isOver ? 'Changing the dates or the venue starts a new revision of the trip, so the plan needs approval again.' : undefined}
      submitLabel="Save changes"
      form={form}
      edit={edit}
      onSubmit={submit}
      onClose={onClose}
    >
      {!isOver && <EventFields draft={edit.draft} event={event} set={edit.set} />}
      <DateInput label="Date it took place" value={edit.draft.actual_date} onChange={(actual_date) => edit.set({ actual_date })} />
      <Field label={fieldLabels.outcome}>
        <TextArea rows={4} maxLength={MAX_OUTCOME} value={edit.draft.outcome} onChange={(e) => edit.set({ outcome: e.target.value })} />
      </Field>
    </FormDrawer>
  )
}

export function EventFormDrawer({ event, ...rest }: Readonly<Props>) {
  return event ? <EditEventDrawer event={event} {...rest} /> : <NewEventDrawer {...rest} />
}
