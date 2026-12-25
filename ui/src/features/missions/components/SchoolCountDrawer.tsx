import { useState } from 'react'
import { MemberSearch, MemberSelect, useMemberChoices } from '@/features/teams'
import { changesOf } from '@/lib/records/drafts'
import type { RetreatDay, SchoolCount, SchoolCountInput } from '../api/types'
import { useDraft } from '../hooks/useDraft'
import { useRetreatMutations } from '../hooks/useRetreatMutations'
import { useSchoolChoices } from '../hooks/useSchoolChoices'
import { cleaned, countDraft, fieldLabels } from '../model/drafts'
import { schoolCountProblem } from '../model/validation'
import { FormDrawer } from './FormDrawer'
import { CountField, SchoolSelect, TextField } from './parts'

type Plan = Omit<SchoolCountInput, 'school_id'>

function PlanFields({ draft, custodianName, disabled, set }: Readonly<{ draft: Plan; custodianName?: string; disabled?: boolean; set: (change: Partial<Plan>) => void }>) {
  const choices = useMemberChoices()
  return (
    <>
      <CountField label={fieldLabels.planned_count} value={draft.planned_count} disabled={disabled} onChange={(planned_count) => set({ planned_count })} />
      {!disabled && <MemberSearch choices={choices} />}
      <MemberSelect
        label={fieldLabels.custodian_id}
        choices={choices}
        none="Nobody yet"
        disabled={disabled}
        value={draft.custodian_id ?? ''}
        chosenName={custodianName}
        onChange={(id) => set({ custodian_id: id || null })}
      />
      <TextField
        label={fieldLabels.roster_reference}
        value={draft.roster_reference}
        maxLength={15}
        placeholder="RST-28-KB"
        disabled={disabled}
        onChange={(reference) => set({ roster_reference: reference.toUpperCase() })}
      />
      <p className="text-xs text-ink-soft">The names stay on the school’s own list. Only its reference belongs here, never a name or anything else about a student.</p>
    </>
  )
}

interface Props {
  day: RetreatDay
  /** Null counts another school. */
  count: SchoolCount | null
  mayPlan: boolean
  mayRecord: boolean
  onClose: () => void
  onSaved: (saved: SchoolCount) => void
}

function NewCountDrawer({ day, onClose, onSaved }: Readonly<Pick<Props, 'day' | 'onClose' | 'onSaved'>>) {
  const { form, addCount } = useRetreatMutations()
  const schools = useSchoolChoices()
  const [draft, setDraft] = useState<SchoolCountInput>({ school_id: '', planned_count: null, custodian_id: null, roster_reference: '' })
  const set = (change: Partial<SchoolCountInput>) => setDraft((current) => ({ ...current, ...change }))
  const submit = () => {
    const input = cleaned(draft)
    const problem = schoolCountProblem(input)
    if (problem) return form.refuse(problem)
    addCount(day.id, input, onSaved)
  }
  return (
    <FormDrawer title={`Add a school to day ${day.day_number}`} submitLabel="Add school" form={form} onSubmit={submit} onClose={onClose}>
      <SchoolSelect choices={schools} value={draft.school_id} onChange={(school_id) => set({ school_id })} />
      <PlanFields draft={draft} set={set} />
    </FormDrawer>
  )
}

function EditCountDrawer({ day, count, mayPlan, mayRecord, onClose, onSaved }: Readonly<Props & { count: SchoolCount }>) {
  const { form, updateCount } = useRetreatMutations()
  const edit = useDraft(count, countDraft)
  const { draft, set } = edit
  const submit = () => {
    const input = cleaned(draft)
    const problem = schoolCountProblem(input)
    if (problem) return form.refuse(problem)
    const changes = changesOf(edit.base, input)
    if (Object.keys(changes).length === 0) return onClose()
    updateCount({ id: count.id, day_id: count.day_id, version: edit.version }, changes, onSaved)
  }
  return (
    <FormDrawer title={count.school_name} subtitle={`Day ${day.day_number}`} submitLabel="Save counts" form={form} edit={edit} onSubmit={submit} onClose={onClose}>
      <CountField label={fieldLabels.actual_count} value={draft.actual_count} disabled={!mayRecord} onChange={(actual_count) => set({ actual_count })} />
      <p className="text-xs text-ink-soft">
        Recording how many came leaves the approvals as they are.{' '}
        {mayPlan ? 'Changing how many are planned starts a new revision, so the plan needs approval again.' : 'You cannot change how many are planned.'}
      </p>
      <PlanFields draft={draft} custodianName={count.custodian_name} disabled={!mayPlan} set={set} />
    </FormDrawer>
  )
}

export function SchoolCountDrawer({ count, ...rest }: Readonly<Props>) {
  return count ? <EditCountDrawer count={count} {...rest} /> : <NewCountDrawer {...rest} />
}
