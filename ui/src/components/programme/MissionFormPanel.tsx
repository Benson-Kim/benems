import { useEffect, useId, useRef, useState, type SubmitEvent, type ReactNode } from 'react'
import { useTeamMembers } from '@/lib/teamMembers'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { formatDate } from '@/lib/dates'
import { inputClass, labelClass } from '@/lib/formStyles'
import { UserFacingError } from '@/lib/errors'
import type { FieldDisplay, FieldLabels } from '@/lib/staleSave'
import { useSignedInUser } from '@/lib/session'
import type { StoredMission } from '@/lib/eventStore'
import { eventOwners, isEventQuery } from '@/lib/events'
import {
  createMission,
  label,
  memberName,
  missionProblem,
  phasesFor,
  startsNewRevision,
  updateMission,
  type MissionInput,
} from '@/lib/missions'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'

type Values = Record<Exclude<keyof MissionInput, 'phase'>, string> & { phase: MissionInput['phase'] }

const blank = (): Values => ({
  title: '',
  occurrenceCode: '',
  cycleLabel: '',
  plannedArrival: '',
  plannedDeparture: '',
  usLiaisonId: '',
  kenyaCoordinatorId: '',
  phase: 'DRAFT',
  venue: '',
})

const valuesOf = (t: StoredMission): Values => ({
  title: t.title,
  occurrenceCode: t.occurrenceCode,
  cycleLabel: t.cycleLabel,
  plannedArrival: t.plannedArrival ?? '',
  plannedDeparture: t.plannedDeparture ?? '',
  usLiaisonId: t.usLiaisonId,
  kenyaCoordinatorId: t.kenyaCoordinatorId,
  phase: t.phase,
  venue: t.venue,
})

const labels = {
  title: 'Title',
  occurrenceCode: 'Occurrence code',
  cycleLabel: 'Cycle',
  plannedArrival: 'Planned arrival',
  plannedDeparture: 'Planned departure',
  venue: 'Base',
  usLiaisonId: 'US liaison',
  kenyaCoordinatorId: 'Kenya coordinator',
  phase: 'Phase',
} satisfies FieldLabels<Values>

const person = (id: string) => (id ? memberName(id) : 'Not set')

const display: FieldDisplay<Values> = {
  plannedArrival: formatDate,
  plannedDeparture: formatDate,
  usLiaisonId: person,
  kenyaCoordinatorId: person,
  phase: label,
}

const inputOf = (v: Values): MissionInput => ({
  title: v.title.trim(),
  occurrenceCode: v.occurrenceCode.trim(),
  cycleLabel: v.cycleLabel.trim(),
  plannedArrival: v.plannedArrival || null,
  plannedDeparture: v.plannedDeparture || null,
  usLiaisonId: v.usLiaisonId,
  kenyaCoordinatorId: v.kenyaCoordinatorId,
  phase: v.phase,
  venue: v.venue.trim(),
})

function Field({ label: text, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>{text}</span>
      {children}
    </label>
  )
}

function PersonChoice({
  label: text,
  value,
  people,
  onChange,
}: {
  label: string
  value: string
  people: { id: string; name: string }[]
  onChange: (id: string) => void
}) {
  return (
    <Field label={text}>
      <Select value={value} onChange={(v) => onChange(v)}>
        {!value && <option value="">Choose a team member</option>}
        {value && !people.some((p) => p.id === value) && <option value={value}>{memberName(value)}</option>}
        {people.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </Select>
    </Field>
  )
}

interface MissionFormPanelProps {
  trip?: StoredMission
  onClose: () => void
  onSaved: (saved: StoredMission) => void
}

export function MissionFormPanel({ trip, onClose, onSaved }: MissionFormPanelProps) {
  useTeamMembers()
  const queryClient = useQueryClient()
  const formId = useId()
  const people = eventOwners()
  const user = useSignedInUser()
  const [values, setValues] = useState<Values>(() => (trip ? valuesOf(trip) : blank()))
  const [error, setError] = useState<string | null>(null)
  const inFlightRef = useRef(false)
  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])
  const conflict = useStaleSave(trip)
  const set = <K extends keyof Values>(key: K) => (value: Values[K]) => setValues((v) => ({ ...v, [key]: value }))
  const base = conflict.base
  const phases = phasesFor(user, base)
  const newRevision = base && base.approvals.length > 0 && startsNewRevision(base, inputOf(values))

  const save = useMutation({
    mutationFn: ({ input, base }: { input: MissionInput; base?: StoredMission }) =>
      base ? updateMission(base.id, base.version, input) : createMission(input),
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ predicate: isEventQuery })
      if (mountedRef.current) onSaved(saved)
    },
    onError: (err, { base }) => {
      if (conflict.caught(err, base?.id)) {
        void queryClient.invalidateQueries({ predicate: isEventQuery })
        return
      }
      if (mountedRef.current) setError(err instanceof UserFacingError && err.message.trim() ? err.message : 'This mission trip could not be saved. Try again.')
    },
    onSettled: () => {
      inFlightRef.current = false
    },
  })

  const send = (base?: StoredMission): boolean => {
    if (inFlightRef.current || save.isPending) return false
    const input = inputOf(values)
    const problem = missionProblem(input, base?.id)
    setError(problem)
    if (problem) return false
    inFlightRef.current = true
    save.mutate({ input, base })
    return true
  }

  const safeClose = () => {
    if (!inFlightRef.current && !save.isPending) onClose()
  }

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (inFlightRef.current || save.isPending || conflict.stale !== null) return
    send(base)
  }

  const text = (key: Exclude<keyof Values, 'phase'>, placeholder?: string) => (
    <input className={inputClass} value={values[key]} placeholder={placeholder} onChange={(e) => set(key)(e.target.value)} />
  )

  return (
    <SidePanel
      open
      onClose={safeClose}
      title={base ? `Edit ${base.title}` : 'New mission trip'}
      subtitle={base?.occurrenceCode}
      footer={
        <>
          <Button type="button" disabled={save.isPending} onClick={safeClose}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={save.isPending || conflict.stale !== null}>
            {base ? 'Save changes' : 'Add mission trip'}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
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
            busy={save.isPending}
            onLoadLatest={() => {
              setError(null)
              conflict.loadLatest((current) => setValues(valuesOf(current)))
            }}
            onOverwrite={() => conflict.overwrite(send)}
            onClose={safeClose}
          />
        )}
        <Field label={labels.title}>
          <input className={inputClass} value={values.title} onChange={(e) => set('title')(e.target.value)} autoFocus />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={labels.occurrenceCode}>{text('occurrenceCode', 'MT-2028')}</Field>
          <Field label={labels.cycleLabel}>{text('cycleLabel', '2028 cycle')}</Field>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={labels.plannedArrival}>
            <DateField value={values.plannedArrival} onChange={set('plannedArrival')} />
          </Field>
          <Field label={labels.plannedDeparture}>
            <DateField value={values.plannedDeparture} min={values.plannedArrival || undefined} onChange={set('plannedDeparture')} />
          </Field>
        </div>
        <Field label={labels.venue}>{text('venue')}</Field>
        {newRevision && (
          <p role="status" className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
            Changing the dates or base, or cancelling the trip, starts programme revision {base.programmeRevision + 1}. Approvals given for revision{' '}
            {base.programmeRevision} will show as stale and need to be given again.
          </p>
        )}
        <PersonChoice label={labels.usLiaisonId} value={values.usLiaisonId} people={people} onChange={set('usLiaisonId')} />
        <PersonChoice label={labels.kenyaCoordinatorId} value={values.kenyaCoordinatorId} people={people} onChange={set('kenyaCoordinatorId')} />
        <Field label={labels.phase}>
          <Select value={values.phase} onChange={(v) => set('phase')(v as Values['phase'])}>
            {phases.map((p) => (
              <option key={p} value={p}>
                {label(p)}
              </option>
            ))}
          </Select>
        </Field>
      </form>
    </SidePanel>
  )
}
