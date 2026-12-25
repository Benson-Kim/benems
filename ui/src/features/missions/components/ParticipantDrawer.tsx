import { useState } from 'react'
import { MemberSearch, MemberSelect, useMemberChoices } from '@/features/teams'
import { changesOf } from '@/lib/records/drafts'
import type { ParticipantInput, Participation, ProgrammeEvent } from '../api/types'
import { useDraft } from '../hooks/useDraft'
import { useParticipantMutations } from '../hooks/useEventPartMutations'
import { fieldLabels, participantDraft } from '../model/drafts'
import { ATTENDANCES, isClosed, PRIMARY_GROUPS, RSVPS } from '../model/enums'
import { canChange, canRecord } from '../model/viewModels'
import { FormDrawer } from './FormDrawer'
import { CodeSelect } from './parts'

interface Props {
  event: ProgrammeEvent
  /** Null adds somebody. */
  person: Participation | null
  onClose: () => void
  onSaved: (saved: Participation) => void
}

const GRADUATE_NOTE = 'A graduate leader has to be linked to their graduate record on the Team page first.'

function AddPersonDrawer({ event, onClose, onSaved }: Readonly<Omit<Props, 'person'>>) {
  const { form, addPerson } = useParticipantMutations()
  const choices = useMemberChoices()
  const [draft, setDraft] = useState<ParticipantInput>({ member_id: '', group: 'OTHER_ADULT', rsvp: 'NOT_CONTACTED' })
  const set = (change: Partial<ParticipantInput>) => setDraft((current) => ({ ...current, ...change }))
  return (
    <FormDrawer
      title="Add a person"
      subtitle={`Adults who take part in ${event.title}. Students are only ever counted.`}
      submitLabel="Add person"
      form={form}
      onSubmit={() => (draft.member_id ? addPerson(event.id, draft, onSaved) : form.refuse('Choose a team member.'))}
      onClose={onClose}
    >
      <MemberSearch choices={choices} />
      <MemberSelect label="Team member" choices={choices} value={draft.member_id} onChange={(member_id) => set({ member_id })} />
      <CodeSelect label={fieldLabels.group} value={draft.group} options={PRIMARY_GROUPS} onChange={(group) => set({ group })} />
      {draft.group === 'GRAD_LEADER' && <p className="text-xs text-ink-soft">{GRADUATE_NOTE}</p>}
      <CodeSelect label={fieldLabels.rsvp} value={draft.rsvp} options={RSVPS} onChange={(rsvp) => set({ rsvp })} />
    </FormDrawer>
  )
}

function EditPersonDrawer({ event, person, onClose, onSaved }: Readonly<Props & { person: Participation }>) {
  const { form, update } = useParticipantMutations()
  const edit = useDraft(person, participantDraft)
  const { draft, set } = edit
  const isEditable = canChange(event)
  const isRetreat = event.type === 'RETREAT'

  const submit = () => {
    const changes = changesOf(edit.base, draft)
    if (Object.keys(changes).length === 0) return onClose()
    update({ id: person.id, event_id: person.event_id, version: edit.version }, changes, onSaved)
  }

  return (
    <FormDrawer title={person.member_name} subtitle={event.title} submitLabel="Save changes" form={form} edit={edit} onSubmit={submit} onClose={onClose}>
      <CodeSelect label={fieldLabels.group} value={draft.group} options={PRIMARY_GROUPS} disabled={!isEditable} onChange={(group) => set({ group })} />
      {draft.group === 'GRAD_LEADER' && person.group !== 'GRAD_LEADER' && <p className="text-xs text-ink-soft">{GRADUATE_NOTE}</p>}
      <CodeSelect label={fieldLabels.rsvp} value={draft.rsvp} options={RSVPS} disabled={!isEditable} onChange={(rsvp) => set({ rsvp })} />
      <CodeSelect
        label={fieldLabels.attendance}
        value={draft.attendance}
        options={ATTENDANCES}
        disabled={isRetreat || !canRecord(event)}
        onChange={(attendance) => set({ attendance })}
      />
      {isRetreat && <p className="text-xs text-ink-soft">Attendance at a retreat is worked out from its three days. Record it on each day.</p>}
      {isClosed(event.phase) && !isRetreat && <p className="text-xs text-ink-soft">This is over, so only attendance can still be recorded.</p>}
    </FormDrawer>
  )
}

export function ParticipantDrawer({ person, ...rest }: Readonly<Props>) {
  return person ? <EditPersonDrawer person={person} {...rest} /> : <AddPersonDrawer {...rest} />
}
