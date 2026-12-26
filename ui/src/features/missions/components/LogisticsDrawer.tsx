import { useState } from 'react'
import { MemberSearch, MemberSelect, useMemberChoices, type MemberChoiceList } from '@/features/teams'
import { changesOf } from '@/lib/records/drafts'
import type { LogisticsInput, LogisticsItem, ProgrammeEvent } from '../api/types'
import { useDraft } from '../hooks/useDraft'
import { useLogisticsMutations } from '../hooks/useEventPartMutations'
import { cleaned, fieldLabels, logisticsDraft } from '../model/drafts'
import { LOGISTICS_CATEGORIES, LOGISTICS_STEPS } from '../model/enums'
import { logisticsProblem, MAX_LABEL, MAX_UNIT } from '../model/validation'
import { FormDrawer } from './FormDrawer'
import { CodeSelect, CountField, TextField } from './parts'

interface FieldsProps {
  draft: LogisticsInput
  choices: MemberChoiceList
  chosenName?: string
  disabled?: boolean
  set: (change: Partial<LogisticsInput>) => void
}

function ItemFields({ draft, choices, chosenName, disabled, set }: Readonly<FieldsProps>) {
  return (
    <>
      <TextField label={fieldLabels.label} value={draft.label} maxLength={MAX_LABEL} placeholder="Bus for school visits" disabled={disabled} onChange={(label) => set({ label })} />
      <CodeSelect label={fieldLabels.category} value={draft.category} options={LOGISTICS_CATEGORIES} disabled={disabled} onChange={(category) => set({ category })} />
      <div className="grid gap-4 sm:grid-cols-2">
        <CountField label={fieldLabels.required_quantity} value={draft.required_quantity} disabled={disabled} onChange={(required_quantity) => set({ required_quantity })} />
        <TextField label={fieldLabels.unit} value={draft.unit} maxLength={MAX_UNIT} placeholder="buses" disabled={disabled} onChange={(unit) => set({ unit })} />
      </div>
      <MemberSearch choices={choices} />
      <MemberSelect
        label={fieldLabels.responsible_id}
        choices={choices}
        none="Nobody yet"
        disabled={disabled}
        value={draft.responsible_id ?? ''}
        chosenName={chosenName}
        onChange={(id) => set({ responsible_id: id || null })}
      />
    </>
  )
}

interface Props {
  event: ProgrammeEvent
  /** Null adds an item. */
  item: LogisticsItem | null
  onClose: () => void
  onSaved: (saved: LogisticsItem) => void
}

function AddItemDrawer({ event, onClose, onSaved }: Readonly<Omit<Props, 'item'>>) {
  const { form, addItem } = useLogisticsMutations()
  const choices = useMemberChoices()
  const [draft, setDraft] = useState<LogisticsInput>({ category: 'TRANSPORT', label: '', required_quantity: null, unit: '', responsible_id: null })

  const submit = () => {
    const input = cleaned(draft)
    const problem = logisticsProblem(input)
    if (problem) return form.refuse(problem)
    addItem(event.id, input, onSaved)
  }

  return (
    <FormDrawer title="Add an item" subtitle={event.title} submitLabel="Add item" form={form} onSubmit={submit} onClose={onClose}>
      <ItemFields draft={draft} choices={choices} set={(change) => setDraft((current) => ({ ...current, ...change }))} />
    </FormDrawer>
  )
}

function EditItemDrawer({ item, onClose, onSaved }: Readonly<Props & { item: LogisticsItem }>) {
  const { form, update } = useLogisticsMutations()
  const choices = useMemberChoices()
  const edit = useDraft(item, logisticsDraft)
  const { draft, set } = edit
  const isCancelled = item.state === 'CANCELLED' && draft.state === 'CANCELLED'

  const submit = () => {
    const input = cleaned(draft)
    const problem = logisticsProblem(input)
    if (problem) return form.refuse(problem)
    const changes = changesOf(edit.base, input)
    if (Object.keys(changes).length === 0) return onClose()
    update({ id: item.id, event_id: item.event_id, version: edit.version }, changes, onSaved)
  }

  return (
    <FormDrawer
      title={item.label}
      subtitle="Asking for something else or for more starts a new revision of the plan. Arranging what was asked for does not."
      submitLabel="Save changes"
      form={form}
      edit={edit}
      onSubmit={submit}
      onClose={onClose}
    >
      <CodeSelect label={fieldLabels.state} value={draft.state} options={[item.state, ...LOGISTICS_STEPS[item.state]]} onChange={(state) => set({ state })} />
      {isCancelled && <p className="text-xs text-ink-soft">This item is cancelled. Bring it back as a draft before changing anything else.</p>}
      <ItemFields draft={draft} choices={choices} chosenName={item.responsible_name} disabled={isCancelled} set={set} />
      <CountField label={fieldLabels.confirmed_quantity} value={draft.confirmed_quantity} disabled={isCancelled} onChange={(confirmed_quantity) => set({ confirmed_quantity })} />
    </FormDrawer>
  )
}

export function LogisticsDrawer({ item, ...rest }: Readonly<Props>) {
  return item ? <EditItemDrawer item={item} {...rest} /> : <AddItemDrawer {...rest} />
}
