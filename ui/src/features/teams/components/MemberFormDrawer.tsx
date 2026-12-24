import { useId, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { SidePanel } from '@/components/ui/SidePanel'
import { Checkbox, Switch } from '@/components/ui/Toggles'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { TeamMember } from '../api/types'
import { useDraft } from '../hooks/useDraft'
import { useTeamMember } from '../hooks/useTeamMembers'
import { useTeamMemberMutations } from '../hooks/useTeamMemberMutations'
import { changesOf, cleanMember, fieldLabels, memberDraft } from '../model/drafts'
import { VOLUNTEER_ROLES, type VolunteerRole } from '../model/enums'
import { isNoLongerOpen, MEMBER_WORDS } from '../model/errors'
import { MAX_COUNTY, MAX_NAME, memberProblem } from '../model/validation'
import { EditNotice, ErrorNote, Field } from './parts'

interface Props {
  /** Null adds a new member. */
  row: TeamMember | null
  defaultRoles?: readonly VolunteerRole[]
  onClose: () => void
  onSaved: (saved: TeamMember) => void
}

export function MemberFormDrawer({ row, defaultRoles = [], onClose, onSaved }: Readonly<Props>) {
  const formId = useId()
  const { data: member, error } = useTeamMember(row)
  const { form, create, update } = useTeamMemberMutations()
  const edit = useDraft(member ?? null, (record: TeamMember | null) => memberDraft(record, defaultRoles))
  const { draft, set } = edit
  const isGone = isNoLongerOpen(error)

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy || edit.overlap || isGone) return
    const input = cleanMember(draft)
    const problem = memberProblem(input)
    if (problem) return form.refuse(problem)
    if (!row) return create(input, onSaved)
    const changes = changesOf(edit.base, input)
    if (Object.keys(changes).length === 0) return onClose()
    set(input)
    update({ id: row.id, version: edit.version }, changes, onSaved)
  }

  const toggleRole = (role: VolunteerRole) =>
    set({ volunteer_roles: VOLUNTEER_ROLES.filter((r) => (r === role) !== draft.volunteer_roles.includes(r)) })

  return (
    <SidePanel
      open
      onClose={() => !form.busy && onClose()}
      title={row ? `Edit ${row.name}` : 'New team member'}
      subtitle={row ? undefined : 'Adding someone gives them no login and no access.'}
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            Close
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={form.busy || edit.overlap !== null || isGone}>
            {form.busy ? 'Saving…' : row ? 'Save changes' : 'Add member'}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        {isGone ? <ErrorNote message={MEMBER_WORDS.closed} /> : <EditNotice edit={edit} form={form} />}
        {!isGone && (
          <fieldset disabled={form.busy} className="space-y-4">
            <Field label={fieldLabels.name}>
              <input className={inputClass} value={draft.name} maxLength={MAX_NAME} autoComplete="off" onChange={(e) => set({ name: e.target.value })} />
            </Field>
            <Field label={fieldLabels.county}>
              <input className={inputClass} value={draft.county} maxLength={MAX_COUNTY} autoComplete="off" onChange={(e) => set({ county: e.target.value })} />
            </Field>
            <div role="group" aria-labelledby={`${formId}-roles`} className="space-y-2">
              <p id={`${formId}-roles`} className={labelClass}>
                {fieldLabels.volunteer_roles}
              </p>
              <div className="flex flex-wrap gap-x-4 gap-y-2">
                {VOLUNTEER_ROLES.map((role) => (
                  <Checkbox key={role} label={role} checked={draft.volunteer_roles.includes(role)} onChange={() => toggleRole(role)} />
                ))}
              </div>
              <p className="text-xs text-ink-soft">Leave all unticked for someone who is not a volunteer.</p>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={fieldLabels.since}>
                <DateField value={draft.since ?? ''} onChange={(iso) => set({ since: iso || null })} />
              </Field>
              <Field label={fieldLabels.active_until}>
                <DateField value={draft.active_until ?? ''} onChange={(iso) => set({ active_until: iso || null })} />
              </Field>
            </div>
            <Switch label={fieldLabels.on_leave} checked={draft.on_leave} onChange={(e) => set({ on_leave: e.target.checked })} />
          </fieldset>
        )}
      </form>
      {form.modal}
    </SidePanel>
  )
}
