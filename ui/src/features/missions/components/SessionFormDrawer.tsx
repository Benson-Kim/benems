import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { TextArea } from '@/components/ui/TextArea'
import { MemberSearch, MemberSelect, useMemberChoices } from '@/features/teams'
import { changesOf } from '@/lib/records/drafts'
import type { RetreatSession, SessionChanges, SessionInput } from '../api/types'
import { useDraft } from '../hooks/useDraft'
import { useRetreatMutations } from '../hooks/useRetreatMutations'
import { cleaned, fieldLabels, sessionDraft } from '../model/drafts'
import { MAX_OBJECTIVE, MAX_TITLE, sessionProblem } from '../model/validation'
import { confirmCancelSession } from '../model/viewModels'
import { FormDrawer } from './FormDrawer'
import { CodeSelect, Field, TextField, TimeInput } from './parts'

interface FieldsProps {
  draft: SessionInput
  ownerName?: string
  set: (change: Partial<SessionInput>) => void
}

function SessionFields({ draft, ownerName, set }: Readonly<FieldsProps>) {
  const choices = useMemberChoices()
  return (
    <>
      <TextField label={fieldLabels.title} value={draft.title} maxLength={MAX_TITLE} onChange={(title) => set({ title })} />
      <Field label={fieldLabels.objective}>
        <TextArea rows={3} maxLength={MAX_OBJECTIVE} value={draft.objective} onChange={(e) => set({ objective: e.target.value })} />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <TimeInput label={fieldLabels.start_time} value={draft.start_time} onChange={(start_time) => set({ start_time })} />
        <TimeInput label={fieldLabels.end_time} value={draft.end_time} onChange={(end_time) => set({ end_time })} />
      </div>
      <MemberSearch choices={choices} />
      <MemberSelect
        label={fieldLabels.owner_id}
        choices={choices}
        none="Nobody yet"
        value={draft.owner_id ?? ''}
        chosenName={ownerName}
        onChange={(id) => set({ owner_id: id || null })}
      />
    </>
  )
}

interface Props {
  dayId: string
  /** Null adds a session to the day. */
  session: RetreatSession | null
  onClose: () => void
  onSaved: (saved: RetreatSession) => void
}

const REVISION_NOTE = 'A new or changed session starts a new revision, so the plan needs approval again.'

function NewSessionDrawer({ dayId, onClose, onSaved }: Readonly<Omit<Props, 'session'>>) {
  const { form, addSession } = useRetreatMutations()
  const [draft, setDraft] = useState<SessionInput>({ title: '', objective: '', start_time: null, end_time: null, owner_id: null })
  const submit = () => {
    const input = cleaned(draft)
    const problem = sessionProblem(input)
    if (problem) return form.refuse(problem)
    addSession(dayId, input, onSaved)
  }
  return (
    <FormDrawer title="New session" subtitle={REVISION_NOTE} submitLabel="Add session" form={form} onSubmit={submit} onClose={onClose}>
      <SessionFields draft={draft} set={(change) => setDraft((current) => ({ ...current, ...change }))} />
    </FormDrawer>
  )
}

function EditSessionDrawer({ session, onClose, onSaved }: Readonly<Props & { session: RetreatSession }>) {
  const { form, updateSession } = useRetreatMutations()
  const edit = useDraft(session, sessionDraft)
  const { draft, set } = edit
  const [asking, setAsking] = useState<Partial<SessionChanges> | null>(null)
  const save = (changes: Partial<SessionChanges>) => updateSession({ id: session.id, version: edit.version }, changes, onSaved)

  const submit = () => {
    const input = cleaned(draft)
    const problem = sessionProblem(input)
    if (problem) return form.refuse(problem)
    const changes = changesOf(edit.base, input)
    if (Object.keys(changes).length === 0) return onClose()
    if (changes.state === 'CANCELLED') setAsking(changes)
    else save(changes)
  }

  return (
    <>
      <FormDrawer title={session.title} subtitle={REVISION_NOTE} submitLabel="Save changes" form={form} edit={edit} onSubmit={submit} onClose={onClose}>
        <SessionFields draft={draft} ownerName={session.owner_name} set={set} />
        <CodeSelect label={fieldLabels.state} value={draft.state} options={['PLANNED', 'CANCELLED']} onChange={(state) => set({ state })} />
      </FormDrawer>
      <ConfirmActionDialog
        asking={asking && confirmCancelSession(session)}
        form={form}
        onConfirm={() => asking && save(asking)}
        onClose={() => setAsking(null)}
      />
    </>
  )
}

export function SessionFormDrawer({ session, ...rest }: Readonly<Props>) {
  return session ? <EditSessionDrawer session={session} {...rest} /> : <NewSessionDrawer {...rest} />
}
