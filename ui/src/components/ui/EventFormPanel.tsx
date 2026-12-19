import { useState, type FormEvent, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { ModalButton } from '@/components/ui/Modal'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { FieldDisplay, FieldLabels } from '@/lib/staleSave'
import type { EventEntry, StoredEvent } from '@/lib/eventStore'
import {
  createEvent,
  eventOwners,
  isEventQuery,
  standaloneEventTypes,
  updateEvent,
  type EventInput,
} from '@/lib/events'
import { label, missionPhases } from '@/lib/missions'

interface Values {
  title: string
  type: EventInput['type']
  edition: string
  ownerId: string
  phase: EventInput['phase']
  localDate: string
  localTime: string
  timezone: string
  venue: string
}

const blank = (): Values => ({
  title: '',
  type: standaloneEventTypes[0],
  edition: '',
  ownerId: eventOwners()[0]?.id ?? '',
  phase: 'DRAFT',
  localDate: '',
  localTime: '',
  timezone: 'Africa/Nairobi',
  venue: '',
})

const valuesOf = (e: StoredEvent): Values => ({
  title: e.title,
  type: e.type,
  edition: e.edition ?? '',
  ownerId: e.ownerId,
  phase: e.phase,
  localDate: e.schedule.localDate ?? '',
  localTime: e.schedule.localTime ?? '',
  timezone: e.schedule.timezone ?? '',
  venue: e.venue ?? '',
})

const labels = {
  title: 'Title',
  type: 'Type',
  edition: 'Edition',
  ownerId: 'Owner',
  phase: 'Phase',
  localDate: 'Date',
  localTime: 'Time',
  timezone: 'Timezone',
  venue: 'Venue',
} satisfies FieldLabels<Values>

const display: FieldDisplay<Values> = {
  type: label,
  phase: label,
  ownerId: (id) => eventOwners().find((o) => o.id === id)?.name ?? id,
}

const problemWith = (v: Values) => {
  if (!v.title.trim()) return 'Enter a title for the event.'
  if (v.localTime && !v.localDate) return 'Enter a date for the time you set.'
  return null
}

const orNull = (text: string) => text.trim() || null

const inputOf = (v: Values): EventInput => ({
  title: v.title.trim(),
  type: v.type,
  edition: orNull(v.edition),
  ownerId: v.ownerId,
  phase: v.phase,
  schedule: { localDate: orNull(v.localDate), localTime: orNull(v.localTime), timezone: orNull(v.timezone) },
  venue: orNull(v.venue),
})

function Field({ label: text, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>{text}</span>
      {children}
    </label>
  )
}

interface EventFormPanelProps {
  event?: StoredEvent
  onClose: () => void
  onSaved: (saved: EventEntry) => void
}

export function EventFormPanel({ event, onClose, onSaved }: EventFormPanelProps) {
  const queryClient = useQueryClient()
  const [values, setValues] = useState<Values>(() => (event ? valuesOf(event) : blank()))
  const [error, setError] = useState<string | null>(null)
  const conflict = useStaleSave(event)
  const set = <K extends keyof Values>(key: K) => (value: Values[K]) => setValues((v) => ({ ...v, [key]: value }))

  const save = useMutation({
    mutationFn: ({ input, base }: { input: EventInput; base?: StoredEvent }) =>
      base ? updateEvent(base.id, base.version, input) : createEvent(input),
    onSuccess: (saved) => {
      void queryClient.invalidateQueries({ predicate: isEventQuery })
      onSaved(saved)
    },
    onError: (err) => {
      if (!conflict.caught(err)) setError('This event could not be saved. Try again.')
    },
  })

  const send = (base?: StoredEvent) => {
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
      title={event ? `Edit ${event.title}` : 'New event'}
      subtitle={event?.id}
      footer={
        <>
          <ModalButton type="button" onClick={onClose}>
            Cancel
          </ModalButton>
          <ModalButton type="submit" form="event-form" variant="primary" disabled={save.isPending || conflict.stale !== null}>
            {event ? 'Save changes' : 'Add event'}
          </ModalButton>
        </>
      }
    >
      <form id="event-form" noValidate onSubmit={submit} className="space-y-4">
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
        <Field label={labels.type}>
          <select className={inputClass} value={values.type} onChange={(e) => set('type')(e.target.value as Values['type'])}>
            {standaloneEventTypes.map((t) => (
              <option key={t} value={t}>
                {label(t)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={labels.edition}>
          <input
            className={inputClass}
            value={values.edition}
            placeholder="Leave blank if not verified"
            onChange={(e) => set('edition')(e.target.value)}
          />
        </Field>
        <Field label={labels.ownerId}>
          <select className={inputClass} value={values.ownerId} onChange={(e) => set('ownerId')(e.target.value)}>
            {eventOwners().map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label={labels.phase}>
          <select className={inputClass} value={values.phase} onChange={(e) => set('phase')(e.target.value as Values['phase'])}>
            {missionPhases.map((p) => (
              <option key={p} value={p}>
                {label(p)}
              </option>
            ))}
          </select>
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={labels.localDate}>
            <input type="date" className={inputClass} value={values.localDate} onChange={(e) => set('localDate')(e.target.value)} />
          </Field>
          <Field label={labels.localTime}>
            <input type="time" className={inputClass} value={values.localTime} onChange={(e) => set('localTime')(e.target.value)} />
          </Field>
        </div>
        <Field label={labels.timezone}>
          <input className={inputClass} value={values.timezone} onChange={(e) => set('timezone')(e.target.value)} />
        </Field>
        <Field label={labels.venue}>
          <input className={inputClass} value={values.venue} onChange={(e) => set('venue')(e.target.value)} />
        </Field>
      </form>
    </SidePanel>
  )
}
