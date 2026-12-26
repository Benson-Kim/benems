import { useId, useState, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { MemberSearch, MemberSelect, useMemberChoices } from '@/features/teams'
import type { Mission, RetreatInput } from '../api/types'
import { useMissionMutations } from '../hooks/useMissionMutations'
import { cleaned, fieldLabels } from '../model/drafts'
import { MAX_TITLE, MAX_VENUE, retreatProblem } from '../model/validation'
import { DateInput, ErrorNote, TextField } from './parts'

interface Props {
  trip: Mission
  onClose: () => void
  onCreated: () => void
}

export function CreateRetreatModal({ trip, onClose, onCreated }: Readonly<Props>) {
  const formId = useId()
  const { form, createRetreat } = useMissionMutations()
  const choices = useMemberChoices()
  const [draft, setDraft] = useState<RetreatInput>({ title: 'Retreat', first_date: null, venue: '', owner_id: null })
  const set = (change: Partial<RetreatInput>) => setDraft((current) => ({ ...current, ...change }))

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    const input = cleaned(draft)
    const problem = retreatProblem(input)
    if (problem) return form.refuse(problem)
    createRetreat(trip, input, onCreated)
  }

  return (
    <>
      <Modal
        open
        onClose={() => !form.busy && onClose()}
        title="Plan the retreat"
        footer={
          <>
            <Button disabled={form.busy} onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" form={formId} variant="primary" disabled={form.busy}>
              {form.busy ? 'Saving…' : 'Create three days'}
            </Button>
          </>
        }
      >
        <form id={formId} noValidate onSubmit={submit} className="space-y-4">
          <p className="text-sm text-ink">
            A trip has one retreat of three days in a row. Days 1, 2 and 3 are created together and cannot be removed; a retreat that will not take place is cancelled
            instead.
          </p>
          <ErrorNote message={form.error} />
          <fieldset disabled={form.busy} className="space-y-4">
            <TextField label={fieldLabels.title} value={draft.title} maxLength={MAX_TITLE} onChange={(title) => set({ title })} />
            <DateInput label="Date of day 1, if known" value={draft.first_date} onChange={(first_date) => set({ first_date })} />
            <TextField label={fieldLabels.venue} value={draft.venue} maxLength={MAX_VENUE} onChange={(venue) => set({ venue })} />
            <MemberSearch choices={choices} />
            <MemberSelect
              label={fieldLabels.owner_id}
              choices={choices}
              none="Nobody yet"
              value={draft.owner_id ?? ''}
              onChange={(id) => set({ owner_id: id || null })}
            />
          </fieldset>
        </form>
      </Modal>
      {form.modal}
    </>
  )
}
