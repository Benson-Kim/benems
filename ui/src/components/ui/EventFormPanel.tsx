import { useEffect, useId, useRef, useState, type SubmitEvent, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { formatDate } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { inputClass, labelClass } from '@/lib/formStyles'
import { memberName } from '@/lib/missions'
import { useTeamMembers } from '@/lib/teamMembers'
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
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { TimeField } from '@/components/ui/TimeField'
import { Select } from '@/components/ui/Select'
import { useAddTeamMember } from '@/components/team/useAddTeamMember'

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
  ownerId: memberName,
  localDate: formatDate,
}

const problemWith = (v: Values) => {
  if (!v.title.trim()) return 'Enter a title for the event.'
  if (!v.ownerId) return 'Choose an owner for the event.'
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
  useTeamMembers()
  const queryClient = useQueryClient()
  const formId = useId()
  const [values, setValues] = useState<Values>(() => (event ? valuesOf(event) : blank()))
  const [error, setError] = useState<string | null>(null)
  const inFlightRef = useRef(false)
  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])
  const conflict = useStaleSave(event)
  const set = <K extends keyof Values>(key: K) => (value: Values[K]) => setValues((v) => ({ ...v, [key]: value }))
  // A missing owner is added inline from the select, then chosen.
  const addOwner = useAddTeamMember({ current: values.ownerId, choose: set('ownerId') })

  const save = useMutation({
    mutationFn: ({ input, base }: { input: EventInput; base?: StoredEvent }) =>
      base ? updateEvent(base.id, base.version, input) : createEvent(input),
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ predicate: isEventQuery })
      if (mountedRef.current) onSaved(saved)
    },
    onError: (err, { base }) => {
      if (conflict.caught(err, base?.id)) {
        void queryClient.invalidateQueries({ predicate: isEventQuery })
        return
      }
      if (mountedRef.current) setError(err instanceof UserFacingError && err.message.trim() ? err.message : 'This event could not be saved. Try again.')
    },
    onSettled: () => {
      inFlightRef.current = false
    },
  })

  const send = (base?: StoredEvent): boolean => {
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

  return (
    <SidePanel
      open
      onClose={safeClose}
      title={conflict.base ? `Edit ${conflict.base.title}` : 'New event'}
      subtitle={conflict.base?.id}
      footer={
        <>
          <Button type="button" onClick={safeClose} disabled={save.isPending}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={save.isPending || conflict.stale !== null}>
            {conflict.base ? 'Save changes' : 'Add event'}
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
        <Field label={labels.type}>
          <Select value={values.type} onChange={(v) => set('type')(v as Values['type'])}>
            {standaloneEventTypes.map((t) => (
              <option key={t} value={t}>
                {label(t)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={labels.edition}>
          <input
            className={inputClass}
            value={values.edition}
            placeholder="Leave blank if not verified"
            onChange={(e) => set('edition')(e.target.value)}
          />
        </Field>
        <div>
          <Field label={labels.ownerId}>
            <Select value={values.ownerId} onChange={(v) => set('ownerId')(v)} onCreate={addOwner.onCreate} createLabel={addOwner.createLabel}>
              {values.ownerId && !eventOwners().some((o) => o.id === values.ownerId) && (
                <option value={values.ownerId}>{memberName(values.ownerId)} (no longer active)</option>
              )}
              {eventOwners().map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </Select>
          </Field>
          {addOwner.section}
          {addOwner.note}
        </div>
        <Field label={labels.phase}>
          <Select value={values.phase} onChange={(v) => set('phase')(v as Values['phase'])}>
            {missionPhases.map((p) => (
              <option key={p} value={p}>
                {label(p)}
              </option>
            ))}
          </Select>
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={labels.localDate}>
            <DateField value={values.localDate} onChange={set('localDate')} />
          </Field>
          <Field label={labels.localTime}>
            <TimeField value={values.localTime} onChange={set('localTime')} />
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
