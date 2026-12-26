import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { changesOf } from '@/lib/records/drafts'
import type { RetreatDay, RetreatDayChanges } from '../api/types'
import { useDraft } from '../hooks/useDraft'
import { useRetreatMutations } from '../hooks/useRetreatMutations'
import { cleaned, dayDraft, fieldLabels } from '../model/drafts'
import { DAY_STEPS } from '../model/enums'
import { MAX_VENUE } from '../model/validation'
import { confirmDayState } from '../model/viewModels'
import { FormDrawer } from './FormDrawer'
import { CodeSelect, TextField } from './parts'

interface Props {
  day: RetreatDay
  onClose: () => void
  onSaved: (saved: RetreatDay) => void
}

export function RetreatDayDrawer({ day, onClose, onSaved }: Readonly<Props>) {
  const { form, updateDay } = useRetreatMutations()
  const edit = useDraft(day, dayDraft)
  const { draft, set } = edit
  const [asking, setAsking] = useState<Partial<RetreatDayChanges> | null>(null)
  const save = (changes: Partial<RetreatDayChanges>) => updateDay({ id: day.id, version: edit.version }, changes, onSaved)

  const submit = () => {
    const changes = changesOf(edit.base, cleaned(draft))
    if (Object.keys(changes).length === 0) return onClose()
    if (changes.state) setAsking(changes)
    else save(changes)
  }

  return (
    <>
      <FormDrawer
        title={`Day ${day.day_number}`}
        subtitle="The three days follow each other, so a date moves only from the trip’s schedule."
        submitLabel="Save changes"
        form={form}
        edit={edit}
        onSubmit={submit}
        onClose={onClose}
      >
        <TextField label={fieldLabels.venue} value={draft.venue} maxLength={MAX_VENUE} onChange={(venue) => set({ venue })} />
        <CodeSelect label={fieldLabels.state} value={draft.state} options={[day.state, ...DAY_STEPS[day.state]]} onChange={(state) => set({ state })} />
      </FormDrawer>
      <ConfirmActionDialog
        asking={asking?.state ? confirmDayState(day, asking.state) : null}
        form={form}
        onConfirm={() => asking && save(asking)}
        onClose={() => setAsking(null)}
      />
    </>
  )
}
