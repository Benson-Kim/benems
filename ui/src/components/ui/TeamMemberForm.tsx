import { useState, type FormEvent, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { EditedStamp } from '@/components/ui/EditedStamp'
import { ModalButton } from '@/components/ui/Modal'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { FieldDisplay, FieldLabels } from '@/lib/staleSave'
import { volunteerRoles, type StoredTeamMember, type VolunteerRole } from '@/lib/teamMembers'
import { createTeamMember, MemberInUseError, updateTeamMember, type TeamMemberInput } from '@/lib/teamMemberActions'

interface Values {
  name: string
  roles: VolunteerRole[]
  county: string
  since: string
  onLeave: boolean
  activeUntil: string
}

const valuesOf = (m: StoredTeamMember): Values => ({
  name: m.name,
  roles: m.roles,
  county: m.county ?? '',
  since: m.since ?? '',
  onLeave: m.onLeave,
  activeUntil: m.activeUntil ?? '',
})

const labels = {
  name: 'Full name',
  roles: 'Volunteer roles',
  county: 'County',
  since: 'Since',
  activeUntil: 'Active until',
  onLeave: 'On leave',
} satisfies FieldLabels<Values>

const display: FieldDisplay<Values> = {
  roles: (roles) => volunteerRoles.filter((r) => roles.includes(r)).join(', ') || 'None',
}

const problemWith = (v: Values) => {
  if (v.name.trim().split(/\s+/).length < 2) return 'Enter the member’s first and last name.'
  if (v.since && v.activeUntil && v.activeUntil < v.since) return 'Active until cannot be before the date they joined.'
  return null
}

const orNull = (text: string) => text.trim() || null

const inputOf = (v: Values): TeamMemberInput => ({
  name: v.name.trim().replace(/\s+/g, ' '),
  roles: volunteerRoles.filter((r) => v.roles.includes(r)),
  county: orNull(v.county),
  since: orNull(v.since),
  onLeave: v.onLeave,
  activeUntil: orNull(v.activeUntil),
})

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>{label}</span>
      {children}
    </label>
  )
}

interface TeamMemberFormProps {
  member?: StoredTeamMember
  defaultRoles?: VolunteerRole[]
  onClose: () => void
  onSaved: (saved: StoredTeamMember) => void
}

export function TeamMemberForm({ member, defaultRoles = [], onClose, onSaved }: TeamMemberFormProps) {
  const queryClient = useQueryClient()
  const [values, setValues] = useState<Values>(() =>
    member ? valuesOf(member) : { name: '', roles: defaultRoles, county: '', since: '', onLeave: false, activeUntil: '' },
  )
  const [error, setError] = useState<string | null>(null)
  const conflict = useStaleSave(member)
  const set = <K extends keyof Values>(key: K) => (value: Values[K]) => setValues((v) => ({ ...v, [key]: value }))
  const toggleRole = (role: VolunteerRole) =>
    set('roles')(values.roles.includes(role) ? values.roles.filter((r) => r !== role) : [...values.roles, role])

  const save = useMutation({
    mutationFn: ({ input, base }: { input: TeamMemberInput; base?: StoredTeamMember }) =>
      base ? updateTeamMember(base, input) : createTeamMember(input),
    onSuccess: (saved) => {
      void queryClient.invalidateQueries()
      onSaved(saved)
    },
    onError: (err) => {
      if (err instanceof MemberInUseError) setError(err.message)
      else if (!conflict.caught(err)) setError('This member could not be saved. Try again.')
    },
  })

  const send = (base?: StoredTeamMember) => {
    const problem = problemWith(values)
    setError(problem)
    if (!problem) save.mutate({ input: inputOf(values), base })
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    send(conflict.base)
  }

  return (
    <SidePanel
      open
      onClose={onClose}
      title={member ? `Edit ${member.name}` : 'Add team member'}
      subtitle={member?.id}
      footer={
        <>
          <ModalButton type="button" onClick={onClose}>
            Cancel
          </ModalButton>
          <ModalButton
            type="submit"
            form="team-member-form"
            variant="primary"
            disabled={save.isPending || conflict.stale !== null}
          >
            {member ? 'Save changes' : 'Add member'}
          </ModalButton>
        </>
      }
    >
      <form id="team-member-form" noValidate onSubmit={submit} className="space-y-4">
        {conflict.base && <EditedStamp record={conflict.base} />}
        {error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        {conflict.stale && (
          <StaleSaveNotice
            mine={values}
            current={conflict.stale.current}
            valuesOf={valuesOf}
            labels={labels}
            display={display}
            onLoadLatest={() => conflict.loadLatest((current) => setValues(valuesOf(current)))}
            onOverwrite={() => conflict.overwrite(send)}
            onClose={onClose}
          />
        )}
        <Field label={labels.name}>
          <input className={inputClass} value={values.name} onChange={(e) => set('name')(e.target.value)} autoFocus />
        </Field>
        <fieldset className="space-y-1.5">
          <legend className={labelClass}>{labels.roles}</legend>
          <div className="flex flex-wrap gap-4">
            {volunteerRoles.map((role) => (
              <label key={role} className="inline-flex items-center gap-2 text-sm text-ink">
                <input type="checkbox" checked={values.roles.includes(role)} onChange={() => toggleRole(role)} />
                {role}
              </label>
            ))}
          </div>
          <p className="text-xs text-ink-soft">Leave all unticked for team members who are not volunteers.</p>
        </fieldset>
        <Field label={labels.county}>
          <input className={inputClass} value={values.county} onChange={(e) => set('county')(e.target.value)} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={labels.since}>
            <input type="date" className={inputClass} value={values.since} onChange={(e) => set('since')(e.target.value)} />
          </Field>
          <Field label={labels.activeUntil}>
            <input
              type="date"
              className={inputClass}
              value={values.activeUntil}
              onChange={(e) => set('activeUntil')(e.target.value)}
            />
          </Field>
        </div>
        <label className="inline-flex items-center gap-2 text-sm text-ink">
          <input type="checkbox" checked={values.onLeave} onChange={(e) => set('onLeave')(e.target.checked)} />
          On leave, not taking new cases
        </label>
      </form>
    </SidePanel>
  )
}
