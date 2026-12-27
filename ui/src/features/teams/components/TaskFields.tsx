import { DateField } from '@/components/ui/DateField'
import { MultiSelect } from '@/components/ui/MultiSelect'
import { TextArea } from '@/components/ui/TextArea'
import { Switch } from '@/components/ui/Toggles'
import { inputClass } from '@/lib/formStyles'
import type { Task, TaskInput } from '../api/types'
import { useMemberChoices, usePlaces } from '../hooks/useChoices'
import { useTeamAccess } from '../hooks/useTeamAccess'
import { fieldLabels } from '../model/drafts'
import { MAX_DESCRIPTION, MAX_TITLE } from '../model/validation'
import { Field, LoadOnUse, MemberSearch, MemberSelect, PlaceSelect } from './parts'

interface Props {
  /** The saved task, which names people and places the lists may not offer any more. */
  task: Task | null
  draft: TaskInput
  disabled: boolean
  set: (change: Partial<TaskInput>) => void
}

export function TaskFields({ task, draft, disabled, set }: Readonly<Props>) {
  const { managesOrganization, needsSession } = useTeamAccess()
  const choices = useMemberChoices()
  const events = usePlaces('EVENT')
  const sessions = usePlaces(draft.event_id ? 'RETREAT_SESSION' : null, draft.event_id)

  const people = new Map<string, string>()
  for (const member of choices.members) people.set(member.id, member.name)
  for (const person of task?.collaborators ?? []) people.set(person.member_id, person.name)
  if (task) people.set(task.owner_id, task.owner_name)
  // Someone chosen from an earlier search stays listed under the name found then.
  const helpers = [...people]
    .filter(([id]) => id !== draft.owner_id && (choices.members.some((m) => m.id === id) || draft.collaborator_ids.includes(id)))
    .map(([value, label]) => ({ value, label }))

  return (
    <fieldset disabled={disabled} className="space-y-4">
      <Field label={fieldLabels.title}>
        <input className={inputClass} value={draft.title} maxLength={MAX_TITLE} autoComplete="off" onChange={(e) => set({ title: e.target.value })} />
      </Field>
      <Field label={fieldLabels.description}>
        <TextArea rows={3} value={draft.description} maxLength={MAX_DESCRIPTION} onChange={(e) => set({ description: e.target.value })} />
      </Field>
      <MemberSearch choices={choices} />
      <MemberSelect
        label={fieldLabels.owner_id}
        choices={choices}
        value={draft.owner_id}
        chosenName={people.get(draft.owner_id)}
        // The owner is never also a collaborator.
        onChange={(owner_id) => set({ owner_id, collaborator_ids: draft.collaborator_ids.filter((id) => id !== owner_id) })}
      />
      <LoadOnUse load={choices.load}>
        <MultiSelect
          label={fieldLabels.collaborator_ids}
          values={draft.collaborator_ids}
          options={helpers}
          onChange={(collaborator_ids) => set({ collaborator_ids })}
          placeholder="Add team members who help…"
        />
      </LoadOnUse>
      <PlaceSelect
        label={fieldLabels.event_id}
        list={events}
        value={draft.event_id}
        chosenName={task?.event_id === draft.event_id ? task.event_name : undefined}
        none={managesOrganization ? 'No event' : undefined}
        onChange={(event_id) => set({ event_id, session_id: null, required_for_event: event_id !== null && draft.required_for_event })}
      />
      {draft.event_id && (needsSession || sessions.places.length > 0 || draft.session_id) && (
        <PlaceSelect
          label={fieldLabels.session_id}
          list={sessions}
          value={draft.session_id}
          chosenName={task?.session_id === draft.session_id ? task.session_name : undefined}
          none={needsSession ? undefined : 'The whole event'}
          onChange={(session_id) => set({ session_id })}
        />
      )}
      <Field label={fieldLabels.due_date}>
        <DateField value={draft.due_date ?? ''} onChange={(iso) => set({ due_date: iso || null })} />
      </Field>
      <Switch
        label={fieldLabels.required_for_event}
        checked={draft.required_for_event}
        disabled={!draft.event_id}
        onChange={(e) => set({ required_for_event: e.target.checked })}
      />
    </fieldset>
  )
}
