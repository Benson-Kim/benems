import { useEffect, useId, useRef, useState, type SubmitEvent, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { EditedStamp } from '@/components/ui/EditedStamp'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { Checkbox, Switch } from '@/components/ui/Toggles'
import { formatDate } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { FieldDisplay, FieldLabels } from '@/lib/staleSave'
import { volunteerRoles, type StoredTeamMember, type VolunteerRole } from '@/lib/teamMembers'
import { createTeamMember, fullNameProblem, MemberInUseError, updateTeamMember, type TeamMemberInput } from '@/lib/teamMemberActions'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'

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
  since: formatDate,
  activeUntil: formatDate,
}

const problemWith = (v: Values) => {
  const nameProblem = fullNameProblem(v.name)
  if (nameProblem) return nameProblem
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
  defaultRoles?: readonly VolunteerRole[]
  onClose: () => void
  onSaved: (saved: StoredTeamMember) => void
}

export function TeamMemberForm({ member, defaultRoles = [], onClose, onSaved }: TeamMemberFormProps) {
  const queryClient = useQueryClient()
  const formId = useId()
  const [values, setValues] = useState<Values>(() =>
    member ? valuesOf(member) : { name: '', roles: [...defaultRoles], county: '', since: '', onLeave: false, activeUntil: '' },
  )
  const [error, setError] = useState<string | null>(null)
  const inFlightRef = useRef(false)
  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])
  const conflict = useStaleSave(member)
  const set = <K extends keyof Values>(key: K) => (value: Values[K]) => {
    if (error) setError(null)
    setValues((v) => ({ ...v, [key]: value }))
  }
  const toggleRole = (role: VolunteerRole) => {
    if (error) setError(null)
    setValues((v) => ({
      ...v,
      roles: v.roles.includes(role) ? v.roles.filter((r) => r !== role) : [...v.roles, role],
    }))
  }

  const save = useMutation({
    mutationFn: ({ input, base }: { input: TeamMemberInput; base?: StoredTeamMember }) =>
      base ? updateTeamMember(base, input) : createTeamMember(input),
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries()
      if (mountedRef.current) onSaved(saved)
    },
    onError: (err, { base }) => {
      if (conflict.caught(err, base?.id)) {
        void queryClient.invalidateQueries()
        return
      }
      if (!mountedRef.current) return
      if ((err instanceof MemberInUseError || err instanceof UserFacingError) && err.message.trim()) setError(err.message)
      else setError('This member could not be saved. Try again.')
    },
    onSettled: () => {
      inFlightRef.current = false
    },
  })

  const send = (base?: StoredTeamMember): boolean => {
    if (inFlightRef.current || save.isPending) return false
    const problem = problemWith(values)
    setError(problem)
    if (problem) return false
    inFlightRef.current = true
    save.mutate({ input: inputOf(values), base })
    return true
  }

  const safeClose = () => {
    if (!inFlightRef.current && !save.isPending) onClose()
  }

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (inFlightRef.current || save.isPending || conflict.stale !== null) return
    send(conflict.base)
  }

  const fieldsLocked =
    save.isPending || (conflict.stale !== null && (!conflict.stale.current || Boolean(conflict.stale.current.archivedAt)))

  return (
    <SidePanel
      open
      onClose={safeClose}
      title={conflict.base ? `Edit ${conflict.base.name}` : 'Add team member'}
      subtitle={conflict.base?.id}
      footer={
        <>
          <Button type="button" onClick={safeClose} disabled={save.isPending}>
            Cancel
          </Button>
          <Button
            type="submit"
            form={formId}
            variant="primary"
            disabled={save.isPending || conflict.stale !== null}
          >
            {conflict.base ? 'Save changes' : 'Add member'}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        {conflict.base && <EditedStamp record={conflict.base} />}
        {error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        {conflict.stale && (
          <StaleSaveNotice
            mine={{ ...values, name: values.name.trim().replace(/\s+/g, ' ') }}
            current={conflict.stale.current}
            valuesOf={valuesOf}
            labels={labels}
            display={display}
            busy={save.isPending}
            onLoadLatest={() => {
              setError(null)
              conflict.loadLatest((current) => setValues(valuesOf(current)))
            }}
            onOverwrite={() => conflict.overwrite(send)}
            onClose={safeClose}
          />
        )}
        <fieldset disabled={fieldsLocked} className="space-y-4">
          <Field label={labels.name}>
            <input
              className={inputClass}
              value={values.name}
              autoComplete="name"
              aria-invalid={error !== null && error === fullNameProblem(values.name) ? true : undefined}
              onChange={(e) => set('name')(e.target.value)}
              autoFocus
            />
          </Field>
          <fieldset className="space-y-1.5">
            <legend className={labelClass}>{labels.roles}</legend>
            <div className="flex flex-wrap gap-4">
              {volunteerRoles.map((role) => (
                <Checkbox key={role} checked={values.roles.includes(role)} onChange={() => toggleRole(role)} label={role} />
              ))}
            </div>
            <p className="text-xs text-ink-soft">Leave all unticked for team members who are not volunteers.</p>
          </fieldset>
          <Field label={labels.county}>
            <input className={inputClass} value={values.county} onChange={(e) => set('county')(e.target.value)} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label htmlFor={`${formId}-since`} className={labelClass}>
                {labels.since}
              </label>
              <DateField id={`${formId}-since`} disabled={fieldsLocked} value={values.since} onChange={set('since')} />
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${formId}-active-until`} className={labelClass}>
                {labels.activeUntil}
              </label>
              <DateField
                id={`${formId}-active-until`}
                disabled={fieldsLocked}
                value={values.activeUntil}
                min={values.since || undefined}
                onChange={set('activeUntil')}
              />
            </div>
          </div>
          <Switch checked={values.onLeave} onChange={(e) => set('onLeave')(e.target.checked)} label="On leave, not taking new cases" />
        </fieldset>
      </form>
    </SidePanel>
  )
}
