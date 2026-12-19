import { useState, type FormEvent, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { ModalButton } from '@/components/ui/Modal'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { inputClass, labelClass } from '@/lib/formStyles'
import { UserFacingError } from '@/lib/errors'
import type { FieldDisplay, FieldLabels } from '@/lib/staleSave'
import type { StoredMission } from '@/lib/eventStore'
import { eventOwners, isEventQuery } from '@/lib/events'
import {
  createMission,
  label,
  memberName,
  missionPhases,
  missionProblem,
  startsNewRevision,
  updateMission,
  type MissionInput,
} from '@/lib/missions'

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
      <select className={inputClass} value={value} onChange={(e) => onChange(e.target.value)}>
        {!value && <option value="">Choose a team member</option>}
        {value && !people.some((p) => p.id === value) && <option value={value}>{memberName(value)}</option>}
        {people.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </Field>
  )
}

interface MissionFormPanelProps {
  trip?: StoredMission
  onClose: () => void
  onSaved: (saved: StoredMission) => void
}

export function MissionFormPanel({ trip, onClose, onSaved }: MissionFormPanelProps) {
  const queryClient = useQueryClient()
  const [people] = useState(eventOwners)
  const [values, setValues] = useState<Values>(() => (trip ? valuesOf(trip) : blank()))
  const [error, setError] = useState<string | null>(null)
  const conflict = useStaleSave(trip)
  const set = <K extends keyof Values>(key: K) => (value: Values[K]) => setValues((v) => ({ ...v, [key]: value }))
  const base = conflict.base
  const newRevision = base && base.approvals.length > 0 && startsNewRevision(base, inputOf(values))

  const save = useMutation({
    mutationFn: ({ input, base }: { input: MissionInput; base?: StoredMission }) =>
      base ? updateMission(base.id, base.version, input) : createMission(input),
    onSuccess: (saved) => {
      void queryClient.invalidateQueries({ predicate: isEventQuery })
      onSaved(saved)
    },
    onError: (err) => {
      if (conflict.caught(err)) return
      setError(err instanceof UserFacingError ? err.message : 'This mission trip could not be saved. Try again.')
    },
  })

  const send = (base?: StoredMission) => {
    const input = inputOf(values)
    const problem = missionProblem(input, base?.id)
    setError(problem)
    if (!problem) save.mutate({ input, base })
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    send(base)
  }

  const text = (key: Exclude<keyof Values, 'phase'>, placeholder?: string) => (
    <input className={inputClass} value={values[key]} placeholder={placeholder} onChange={(e) => set(key)(e.target.value)} />
  )

  return (
    <SidePanel
      open
      onClose={onClose}
      title={trip ? `Edit ${trip.title}` : 'New mission trip'}
      subtitle={trip?.occurrenceCode}
      footer={
        <>
          <ModalButton type="button" onClick={onClose}>
            Cancel
          </ModalButton>
          <ModalButton type="submit" form="mission-form" variant="primary" disabled={save.isPending || conflict.stale !== null}>
            {trip ? 'Save changes' : 'Add mission trip'}
          </ModalButton>
        </>
      }
    >
      <form id="mission-form" noValidate onSubmit={submit} className="space-y-4">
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
        <Field label={labels.title}>
          <input className={inputClass} value={values.title} onChange={(e) => set('title')(e.target.value)} autoFocus />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={labels.occurrenceCode}>{text('occurrenceCode', 'MT-2028')}</Field>
          <Field label={labels.cycleLabel}>{text('cycleLabel', '2028 cycle')}</Field>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={labels.plannedArrival}>
            <input type="date" className={inputClass} value={values.plannedArrival} onChange={(e) => set('plannedArrival')(e.target.value)} />
          </Field>
          <Field label={labels.plannedDeparture}>
            <input type="date" className={inputClass} value={values.plannedDeparture} onChange={(e) => set('plannedDeparture')(e.target.value)} />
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
          <select className={inputClass} value={values.phase} onChange={(e) => set('phase')(e.target.value as Values['phase'])}>
            {missionPhases.map((p) => (
              <option key={p} value={p}>
                {label(p)}
              </option>
            ))}
          </select>
        </Field>
      </form>
    </SidePanel>
  )
}
