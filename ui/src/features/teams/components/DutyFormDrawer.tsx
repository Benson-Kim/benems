import { useId, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'
import { SidePanel } from '@/components/ui/SidePanel'
import type { Duty, DutyInput } from '../api/types'
import { useMemberChoices, usePlaces } from '../hooks/useChoices'
import { useDraft } from '../hooks/useDraft'
import { useDuty } from '../hooks/useDuties'
import { useDutyMutations } from '../hooks/useDutyMutations'
import { useTeamAccess } from '../hooks/useTeamAccess'
import { dutyChanges, dutyDraft, fieldLabels } from '../model/drafts'
import { DUTY_SCOPES, DUTY_TYPES, dutyLabels, dutyScopeLabels, type DutyScopeType, type DutyType } from '../model/enums'
import { DUTY_WORDS, isNoLongerOpen } from '../model/errors'
import { dutyProblem } from '../model/validation'
import { EditNotice, ErrorNote, Field, MemberSearch, MemberSelect, PlaceSelect } from './parts'

interface Props {
  /** Null gives out a new duty. */
  row: Duty | null
  onClose: () => void
  onSaved: (saved: Duty) => void
}

function NewDutyFields({ draft, set }: Readonly<{ draft: DutyInput; set: (change: Partial<DutyInput>) => void }>) {
  const choices = useMemberChoices()
  return (
    <>
      <MemberSearch choices={choices} />
      <MemberSelect label={fieldLabels.member_id} choices={choices} value={draft.member_id} onChange={(member_id) => set({ member_id })} />
      <Field label={fieldLabels.duty}>
        <Select value={draft.duty} onChange={(duty) => set({ duty: duty as DutyType })}>
          {DUTY_TYPES.map((type) => (
            <option key={type} value={type}>
              {dutyLabels[type]}
            </option>
          ))}
        </Select>
      </Field>
    </>
  )
}

export function DutyFormDrawer({ row, onClose, onSaved }: Readonly<Props>) {
  const formId = useId()
  const { managesOrganization } = useTeamAccess()
  const { data: duty, error } = useDuty(row)
  const { form, create, update } = useDutyMutations()
  const edit = useDraft(duty ?? null, (record: Duty | null): DutyInput => {
    const draft = dutyDraft(record)
    return record || managesOrganization ? draft : { ...draft, scope_type: 'EVENT' }
  })
  const { draft, set } = edit
  const places = usePlaces(draft.scope_type === 'ORGANIZATION' ? null : draft.scope_type)
  const scopes = DUTY_SCOPES.filter((scope) => managesOrganization || scope !== 'ORGANIZATION')
  const isGone = isNoLongerOpen(error)

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy || edit.overlap || isGone) return
    const problem = dutyProblem(draft)
    if (problem) return form.refuse(problem)
    if (!row) return create(draft, onSaved)
    const changes = dutyChanges(edit.base, draft)
    if (Object.keys(changes).length === 0) return onClose()
    update({ id: row.id, version: edit.version }, changes, onSaved)
  }

  return (
    <SidePanel
      open
      onClose={() => !form.busy && onClose()}
      title={row ? `${dutyLabels[row.duty]}, ${row.member_name}` : 'New duty'}
      subtitle={row ? 'To give this duty to someone else, hand it over instead.' : 'A duty records who is responsible. It gives no access.'}
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            Close
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={form.busy || edit.overlap !== null || isGone}>
            {form.busy ? 'Saving…' : row ? 'Save changes' : 'Add duty'}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        {isGone ? <ErrorNote message={DUTY_WORDS.closed} /> : <EditNotice edit={edit} form={form} />}
        {!isGone && (
          <fieldset disabled={form.busy} className="space-y-4">
            {!row && <NewDutyFields draft={draft} set={set} />}
            <Field label={fieldLabels.scope_type}>
              <Select value={draft.scope_type} onChange={(scope) => set({ scope_type: scope as DutyScopeType, scope_id: null })}>
                {scopes.map((scope) => (
                  <option key={scope} value={scope}>
                    {dutyScopeLabels[scope]}
                  </option>
                ))}
              </Select>
            </Field>
            {draft.scope_type !== 'ORGANIZATION' && (
              <PlaceSelect
                label={dutyScopeLabels[draft.scope_type]}
                list={places}
                value={draft.scope_id}
                chosenName={duty?.scope_id === draft.scope_id ? duty.scope_name : undefined}
                onChange={(scope_id) => set({ scope_id })}
              />
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={fieldLabels.from_date}>
                <DateField value={draft.from_date ?? ''} onChange={(iso) => set({ from_date: iso || null })} />
              </Field>
              <Field label={fieldLabels.until_date}>
                <DateField value={draft.until_date ?? ''} onChange={(iso) => set({ until_date: iso || null })} />
              </Field>
            </div>
          </fieldset>
        )}
      </form>
      {form.modal}
    </SidePanel>
  )
}
