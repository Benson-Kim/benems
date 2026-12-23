import { useEffect, useId, useRef, useState, type SubmitEvent, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { EditedStamp } from '@/components/ui/EditedStamp'
import { StaleSaveNotice } from '@/components/ui/StaleSaveNotice'
import { useStaleSave } from '@/components/ui/useStaleSave'
import { Switch } from '@/components/ui/Toggles'
import { useAddTeamMember } from '@/components/team/useAddTeamMember'
import { inputClass, labelClass } from '@/lib/formStyles'
import { UserFacingError } from '@/lib/errors'
import { canManageTask, taskEventsFor } from '@/lib/teamAccess'
import { useSignedInUser } from '@/lib/session'
import { ConflictError } from '@/lib/mockStore'
import { formatDate } from '@/lib/dates'
import { changedFields, type FieldDisplay, type FieldLabels } from '@/lib/staleSave'
import { eventLink } from '@/lib/events'
import { label, memberName } from '@/lib/missions'
import { useTeamMembers } from '@/lib/teamMembers'
import {
  commandLabel,
  commandsFor,
  createTask,
  maxText,
  maxTitle,
  needsReason,
  taskEventChoices,
  taskOwnerChoices,
  taskProblem,
  transitionProblem,
  transitionTask,
  updateTask,
  type StoredTask,
  type TaskChange,
  type TaskCommand,
  type TaskInput,
} from '@/lib/tasks'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'
import { MultiSelect } from '@/components/ui/MultiSelect'

interface Values {
  title: string
  description: string
  ownerId: string
  collaboratorIds: string[]
  eventId: string
  due: string
  requiredForEvent: boolean
}

const valuesOf = (t?: StoredTask): Values => ({
  title: t?.title ?? '',
  description: t?.description ?? '',
  ownerId: t?.ownerId ?? '',
  collaboratorIds: t?.collaboratorIds ?? [],
  eventId: t?.eventId ?? '',
  due: t?.due ?? '',
  requiredForEvent: t?.requiredForEvent ?? false,
})

const inputOf = (v: Values): TaskInput => ({
  title: v.title.trim(),
  description: v.description.trim(),
  ownerId: v.ownerId,
  collaboratorIds: v.collaboratorIds,
  eventId: v.eventId || null,
  due: v.due || null,
  requiredForEvent: v.requiredForEvent,
})

const labels = {
  title: 'Title',
  description: 'Description',
  ownerId: 'Accountable owner',
  collaboratorIds: 'Collaborators',
  eventId: 'Event',
  due: 'Due date',
  requiredForEvent: 'Required before the event can go ahead',
} satisfies FieldLabels<Values>

const display: FieldDisplay<Values> = {
  ownerId: memberName,
  collaboratorIds: (ids) => ids.map(memberName).join(', '),
  eventId: (id) => eventLink(id)?.title ?? 'Unknown event',
  due: formatDate,
}

const failure = (err: unknown) => (err instanceof UserFacingError && err.message.trim() ? err.message : 'This task could not be saved. Try again.')

const movedMeanwhile =
  'Someone else changed this task while you had it open, so nothing was changed. The latest state is shown below. Check it and try again.'

const isTaskQuery = ({ queryKey }: { queryKey: readonly unknown[] }) => ['tasks', 'team', 'dashboard', 'dashboard-summary', 'messages', 'events', 'event', 'missions', 'mission'].includes(String(queryKey[0]))

function describe(c: TaskChange) {
  if (c.kind === 'CREATED') return `Added for ${memberName(c.to)}`
  if (c.kind === 'ASSIGNED') return `Owner changed from ${memberName(c.from ?? '')} to ${memberName(c.to)}`
  return `${label(c.from ?? '')} to ${label(c.to)}`
}

function Field({ label: text, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>{text}</span>
      {children}
    </label>
  )
}

function Alert({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
      {children}
    </p>
  )
}

interface TaskFormPanelProps {
  task?: StoredTask
  onClose: () => void
  onSaved: () => void
}

export function TaskFormPanel({ task: initial, onClose, onSaved }: TaskFormPanelProps) {
  useTeamMembers()
  const queryClient = useQueryClient()
  const formId = useId()
  const user = useSignedInUser()
  // read each render so a member added (or undone) from the owner select shows at once
  const owners = taskOwnerChoices()
  const events = taskEventsFor(user, taskEventChoices())
  const allowNoEvent = canManageTask(user, null)
  const [task, setTask] = useState(initial)
  // Someone without organization scope files a new task under one of their own events
  const [values, setValues] = useState(() => {
    const start = valuesOf(initial)
    return !initial && !allowNoEvent && !start.eventId && events[0] ? { ...start, eventId: events[0].id } : start
  })
  // Editing needs the task's current event in scope, and saving needs the chosen one in scope too
  const canManage = canManageTask(user, initial ? initial.eventId : values.eventId) && canManageTask(user, values.eventId)
  const [error, setError] = useState<string | null>(null)
  const [reason, setReason] = useState('')
  const [moveError, setMoveError] = useState<string | null>(null)
  const savingRef = useRef(false)
  const movingRef = useRef(false)
  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])
  const conflict = useStaleSave(initial)
  const set = <K extends keyof Values>(key: K, value: Values[K]) => setValues((v) => ({ ...v, [key]: value }))
  // anyone active but the owner; a collaborator who has since left still shows by name
  const collaboratorOptions = [
    ...values.collaboratorIds.filter((id) => !owners.some((p) => p.id === id)).map((id) => ({ value: id, label: memberName(id) })),
    ...owners.filter((p) => p.id !== values.ownerId).map((p) => ({ value: p.id, label: p.name })),
  ]
  // the owner is never also a collaborator
  const chooseOwner = (id: string) => setValues((v) => ({ ...v, ownerId: id, collaboratorIds: v.collaboratorIds.filter((c) => c !== id) }))
  // A missing owner is added from the select's inline section, then chosen.
  const addOwner = useAddTeamMember({ current: values.ownerId, choose: chooseOwner })
  const refresh = () => queryClient.invalidateQueries({ predicate: isTaskQuery })

  const save = useMutation({
    mutationFn: ({ input, base }: { input: TaskInput; base?: StoredTask }) =>
      base ? updateTask(base.id, base.version, input) : createTask(input),
    onSuccess: async () => {
      await refresh()
      if (mountedRef.current) onSaved()
    },
    onError: (err, { base }) => {
      if (conflict.caught(err, base?.id)) {
        void refresh()
        return
      }
      if (mountedRef.current) setError(failure(err))
    },
    onSettled: () => {
      savingRef.current = false
    },
  })

  const move = useMutation({
    mutationFn: ({ current, command, note }: { current: StoredTask; command: TaskCommand; note: string }) =>
      transitionTask(current.id, current.version, command, note),
    onSuccess: async (saved, { current }) => {
      await refresh()
      if (!mountedRef.current) return
      conflict.advance(current, saved)
      setTask(saved)
      setReason('')
      setMoveError(null)
    },
    onError: (err, { current }) => {
      if (!(err instanceof ConflictError)) {
        if (mountedRef.current) setMoveError(failure(err))
        return
      }
      void refresh()
      const latest = err.current as StoredTask | null
      if (!latest || latest.archivedAt) return conflict.caught(err, current.id)
      if (!mountedRef.current) return
      if (changedFields(valuesOf(current), valuesOf(latest), labels, display).length === 0) {
        conflict.advance(current, latest)
      }
      setTask(latest)
      setMoveError(movedMeanwhile)
    },
    onSettled: () => {
      movingRef.current = false
    },
  })

  const busy = save.isPending || move.isPending
  const isBusyNow = () => savingRef.current || movingRef.current || save.isPending || move.isPending

  const send = (base?: StoredTask): boolean => {
    if (isBusyNow()) return false
    const input = inputOf(values)
    const problem = taskProblem(input, base)
    setError(problem)
    if (problem) return false
    savingRef.current = true
    save.mutate({ input, base })
    return true
  }

  const safeClose = () => {
    if (!isBusyNow()) onClose()
  }

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!canManage || isBusyNow() || conflict.stale !== null) return
    send(conflict.base)
  }

  const run = (current: StoredTask, command: TaskCommand) => {
    if (isBusyNow() || conflict.stale !== null) return
    const trimmed = reason.trim()
    const problem = transitionProblem(current.state, command, trimmed)
    if (problem) return setMoveError(problem)
    movingRef.current = true
    move.mutate({ current, command, note: trimmed })
  }

  const linkedEvent = values.eventId && !events.some((e) => e.id === values.eventId) ? eventLink(values.eventId) : null
  const isParticipant = Boolean(task && (task.ownerId === user.memberId || task.collaboratorIds.includes(user.memberId)))
  const canTransition = canManage || isParticipant
  const commands = task && canTransition ? commandsFor(task.state) : []
  const reasonFor = commands.filter(needsReason).map(commandLabel)

  return (
    <SidePanel
      open
      onClose={safeClose}
      title={task ? `Edit ${task.title}` : 'New task'}
      subtitle={task?.id}
      footer={
        <>
          <Button type="button" disabled={busy} onClick={safeClose}>
            Close
          </Button>
          {canManage && (
            <Button type="submit" form={formId} variant="primary" disabled={busy || conflict.stale !== null}>
              {task ? 'Save changes' : 'Add task'}
            </Button>
          )}
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        {error && <Alert>{error}</Alert>}
        {conflict.stale && (
          <StaleSaveNotice
            mine={values}
            current={conflict.stale.current}
            valuesOf={valuesOf}
            labels={labels}
            display={display}
            busy={busy}
            onLoadLatest={() => {
              setError(null)
              setMoveError(null)
              conflict.loadLatest((latest) => {
                setValues(valuesOf(latest))
                setTask(latest)
              })
            }}
            onOverwrite={() =>
              conflict.overwrite((latest) => {
                if (!send(latest)) return false
                setTask(latest)
                return true
              })
            }
            onClose={safeClose}
          />
        )}
        <fieldset disabled={!canManage} className="space-y-4">
        <Field label={labels.title}>
          <input className={inputClass} value={values.title} maxLength={maxTitle} onChange={(e) => set('title', e.target.value)} autoFocus />
        </Field>
        <Field label={labels.description}>
          <TextArea
            rows={3}
            value={values.description}
            maxLength={maxText}
            onChange={(e) => set('description', e.target.value)}
          />
        </Field>
        <div>
          <Field label={labels.ownerId}>
            <Select value={values.ownerId} onChange={chooseOwner} onCreate={addOwner.onCreate} createLabel={addOwner.createLabel}>
              {!values.ownerId && <option value="">Choose a team member</option>}
              {values.ownerId && !owners.some((p) => p.id === values.ownerId) && (
                <option value={values.ownerId}>{memberName(values.ownerId)} (no longer active)</option>
              )}
              {owners.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          </Field>
          {addOwner.section}
          {addOwner.note}
        </div>
        <MultiSelect
          label={labels.collaboratorIds}
          values={values.collaboratorIds}
          options={collaboratorOptions}
          onChange={(ids) => set('collaboratorIds', ids)}
          placeholder="Add team members who help…"
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={labels.eventId}>
            <Select value={values.eventId} onChange={(v) => set('eventId', v)}>
              {allowNoEvent && <option value="">No event</option>}
              {values.eventId && !events.some((e) => e.id === values.eventId) && (
                <option value={values.eventId}>{linkedEvent?.title ?? 'Unknown event'}</option>
              )}
              {events.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.title}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={labels.due}>
            <DateField value={values.due} onChange={(iso) => set('due', iso)} />
          </Field>
        </div>
        <Switch checked={values.requiredForEvent} onChange={(e) => set('requiredForEvent', e.target.checked)} label={labels.requiredForEvent} />
        </fieldset>
      </form>

      {task && (
        <section className="mt-6 space-y-3" aria-label="Task state">
          <EditedStamp record={task} />
          <p className="text-sm text-ink">
            <span className={labelClass}>State</span> {label(task.state)}
            {task.completedAt && ` since ${formatDate(task.completedAt.slice(0, 10))}`}
          </p>
          {moveError && <Alert>{moveError}</Alert>}
          {commands.length > 0 && (
            <>
              <Field label={reasonFor.length ? `Reason (needed to ${reasonFor.join(', ').toLowerCase()})` : 'Reason (optional)'}>
                <TextArea rows={2} value={reason} maxLength={maxText} onChange={(e) => setReason(e.target.value)} />
              </Field>
              <div className="flex flex-wrap gap-2">
                {commands.map((c) => (
                  <Button key={c} type="button" onClick={() => run(task, c)} disabled={busy || conflict.stale !== null}>
                    {commandLabel(c)}
                  </Button>
                ))}
              </div>
            </>
          )}
          <h3 className={labelClass}>History</h3>
          {task.history.length ? (
            <ol className="space-y-2 text-sm text-ink">
              {[...task.history].reverse().map((c) => (
                <li key={`${c.at}-${c.kind}-${c.to}`}>
                  <span className="font-medium">{describe(c)}</span>
                  <span className="text-ink-soft">
                    {' '}
                    by {c.actor}, {formatDate(c.at.slice(0, 10))}
                  </span>
                  {c.reason && <span className="block text-ink-soft">Reason: {c.reason}</span>}
                </li>
              ))}
            </ol>
          ) : (
            <p className="text-sm text-ink-soft">No changes recorded since this task was set up.</p>
          )}
        </section>
      )}
    </SidePanel>
  )
}
