import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { MemberSearch, MemberSelect, useMemberChoices } from '@/features/teams'
import { changesOf } from '@/lib/records/drafts'
import type { Mission, SchoolVisit, VisitChanges, VisitInput } from '../api/types'
import { useVisit } from '../hooks/queries'
import { useDraft } from '../hooks/useDraft'
import { useMissionMutations } from '../hooks/useMissionMutations'
import { useSchoolChoices } from '../hooks/useSchoolChoices'
import { cleaned, fieldLabels, visitDraft } from '../model/drafts'
import { SCHOOL_CONFIRMATIONS } from '../model/enums'
import { isNoLongerOpen, VISIT_WORDS } from '../model/errors'
import { MAX_CONFIRMATION_REFERENCE, MAX_TITLE, MAX_VENUE, newVisitProblem, visitProblem } from '../model/validation'
import { canChange, canRecord, confirmVisitDeclined, isMovable } from '../model/viewModels'
import { FormDrawer } from './FormDrawer'
import { CodeSelect, CountField, DateInput, SchoolSelect, TextField, TimeInput } from './parts'

interface NewProps {
  trip: Mission
  onClose: () => void
  onSaved: (saved: SchoolVisit) => void
}

const NEW_VISIT: VisitInput = { school_id: '', title: '', contact_member_id: null, visit_date: null, local_time: null, venue: '', planned_count: null }

export function NewVisitDrawer({ trip, onClose, onSaved }: Readonly<NewProps>) {
  const { form, createVisit } = useMissionMutations()
  const members = useMemberChoices()
  const schools = useSchoolChoices()
  const [draft, setDraft] = useState(NEW_VISIT)
  const set = (change: Partial<VisitInput>) => setDraft((current) => ({ ...current, ...change }))

  const submit = () => {
    const input = cleaned(draft)
    const problem = newVisitProblem(input)
    if (problem) return form.refuse(problem)
    createVisit(trip, input, onSaved)
  }

  return (
    <FormDrawer
      title="New school visit"
      subtitle="It must fall within the trip. Adding it starts a new revision, so the plan needs approval again."
      submitLabel="Add visit"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <SchoolSelect choices={schools} value={draft.school_id} onChange={(school_id) => set({ school_id })} />
      <TextField label="Title, if the school’s name is not enough" value={draft.title} maxLength={MAX_TITLE} onChange={(title) => set({ title })} />
      <div className="grid gap-4 sm:grid-cols-2">
        <DateInput label="Date" value={draft.visit_date} onChange={(visit_date) => set({ visit_date })} />
        <TimeInput label={fieldLabels.local_time} value={draft.local_time} onChange={(time) => set({ local_time: time })} />
      </div>
      <TextField label="Where to meet" value={draft.venue} maxLength={MAX_VENUE} onChange={(place) => set({ venue: place })} />
      <CountField
        label={fieldLabels.planned_count}
        value={draft.planned_count}
        disabled={!trip.can_plan_counts}
        onChange={(planned_count) => set({ planned_count })}
      />
      <MemberSearch choices={members} />
      <MemberSelect
        label={fieldLabels.contact_member_id}
        choices={members}
        none="Nobody yet"
        value={draft.contact_member_id ?? ''}
        onChange={(id) => set({ contact_member_id: id || null })}
      />
    </FormDrawer>
  )
}

interface FieldsProps {
  visit: SchoolVisit
  draft: VisitChanges
  set: (change: Partial<VisitChanges>) => void
}

function VisitPlanFields({ visit, draft, set }: Readonly<FieldsProps>) {
  const members = useMemberChoices()
  const areDatesFixed = !isMovable(visit)
  return (
    <>
      <TextField label={fieldLabels.title} value={draft.title} maxLength={MAX_TITLE} onChange={(title) => set({ title })} />
      <div className="grid gap-4 sm:grid-cols-2">
        <CodeSelect label={fieldLabels.confirmation} value={draft.confirmation} options={SCHOOL_CONFIRMATIONS} onChange={(confirmation) => set({ confirmation })} />
        <TextField
          label={fieldLabels.confirmation_reference}
          value={draft.confirmation_reference}
          maxLength={MAX_CONFIRMATION_REFERENCE}
          placeholder="Letter 14/2028"
          onChange={(confirmation_reference) => set({ confirmation_reference })}
        />
        <DateInput label={fieldLabels.starts_on} value={draft.starts_on} disabled={areDatesFixed} onChange={(starts_on) => set({ starts_on })} />
        <DateInput label={fieldLabels.ends_on} value={draft.ends_on} disabled={areDatesFixed} onChange={(ends_on) => set({ ends_on })} />
        <TimeInput label={fieldLabels.local_time} value={draft.local_time} disabled={areDatesFixed} onChange={(time) => set({ local_time: time })} />
      </div>
      <TextField label="Where to meet" value={draft.venue} maxLength={MAX_VENUE} onChange={(place) => set({ venue: place })} />
      <MemberSearch choices={members} />
      <MemberSelect
        label={fieldLabels.contact_member_id}
        choices={members}
        none="Nobody yet"
        value={draft.contact_member_id ?? ''}
        chosenName={visit.contact_name}
        onChange={(id) => set({ contact_member_id: id || null })}
      />
    </>
  )
}

interface EditProps {
  row: SchoolVisit
  onClose: () => void
  onSaved: (saved: SchoolVisit) => void
}

export function SchoolVisitDrawer({ row, onClose, onSaved }: Readonly<EditProps>) {
  const { form, updateVisit } = useMissionMutations()
  const { data: latest, error } = useVisit(row.id)
  const visit = latest && latest.version >= row.version ? latest : row
  const edit = useDraft(visit, visitDraft)
  const { draft, set } = edit
  const [isAsking, setIsAsking] = useState(false)
  const mayPlan = canChange(visit)

  const save = (changes: Partial<VisitChanges>) => updateVisit({ id: visit.id, version: edit.version }, changes, onSaved)
  const submit = () => {
    const input = cleaned(draft)
    const problem = visitProblem(input)
    if (problem) return form.refuse(problem)
    const changes = changesOf(edit.base, input)
    if (Object.keys(changes).length === 0) return onClose()
    if (changes.confirmation === 'DECLINED') return setIsAsking(true)
    save(changes)
  }

  return (
    <>
      <FormDrawer
        title={visit.school_name}
        subtitle="Students are only counted. Never write down who they are."
        submitLabel="Save changes"
        form={form}
        edit={edit}
        closed={isNoLongerOpen(error) ? VISIT_WORDS.closed : null}
        onSubmit={submit}
        onClose={onClose}
      >
        {mayPlan && <VisitPlanFields visit={visit} draft={draft} set={set} />}
        <div className="grid gap-4 sm:grid-cols-2">
          <CountField
            label={fieldLabels.planned_count}
            value={draft.planned_count}
            disabled={!visit.can_plan_counts || !mayPlan}
            onChange={(planned_count) => set({ planned_count })}
          />
          <CountField label={fieldLabels.actual_count} value={draft.actual_count} disabled={!canRecord(visit)} onChange={(actual_count) => set({ actual_count })} />
        </div>
        <p className="text-xs text-ink-soft">Recording how many came leaves the approvals as they are. Changing how many are planned starts a new revision.</p>
      </FormDrawer>
      <ConfirmActionDialog
        asking={isAsking ? confirmVisitDeclined(visit) : null}
        form={form}
        onConfirm={() => save(changesOf(edit.base, cleaned(draft)))}
        onClose={() => setIsAsking(false)}
      />
    </>
  )
}
