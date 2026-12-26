import { useId, useState, type ReactNode, type SubmitEvent } from 'react'
import { unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate, formatDateTime } from '@/lib/dates'
import { labelClass } from '@/lib/formStyles'
import type { Task } from '../api/types'
import { useDraft } from '../hooks/useDraft'
import { useTaskDetail } from '../hooks/useTaskDetail'
import { useTaskMutations } from '../hooks/useTaskMutations'
import { useTeamAccess } from '../hooks/useTeamAccess'
import { changesOf, cleanTask, taskDraft } from '../model/drafts'
import { isClosed, taskCommandLabels, taskStates, type TaskCommand } from '../model/enums'
import { isNoLongerOpen, TASK_WORDS } from '../model/errors'
import { taskProblem } from '../model/validation'
import { confirmArchiveTask, confirmRestoreTask, confirmTaskStep, historyLine, linkedTo, type Confirmation } from '../model/viewModels'
import { ConfirmActionDialog } from './ConfirmActionDialog'
import { EditNotice, ErrorNote, LoadFailure, LoadMore, SavedNote } from './parts'
import { TaskFields } from './TaskFields'

type Step = TaskCommand | 'ARCHIVE' | 'RESTORE'

const confirmationOf = (step: Step, task: Task): Confirmation => {
  if (step === 'ARCHIVE') return confirmArchiveTask(task)
  return step === 'RESTORE' ? confirmRestoreTask(task) : confirmTaskStep(step)
}

function Fact({ label, children }: Readonly<{ label: string; children: ReactNode }>) {
  return (
    <div className="space-y-0.5">
      <dt className={labelClass}>{label}</dt>
      <dd className="text-sm text-ink">{children}</dd>
    </div>
  )
}

function TaskFacts({ task }: Readonly<{ task: Task }>) {
  return (
    <dl className="grid gap-4 sm:grid-cols-2">
      {task.description && (
        <div className="sm:col-span-2">
          <Fact label="Description">
            <span className="whitespace-pre-wrap">{task.description}</span>
          </Fact>
        </div>
      )}
      <Fact label="Owner">{task.owner_name}</Fact>
      <Fact label="Collaborators">{task.collaborators.length ? task.collaborators.map((c) => c.name).join(', ') : unknown('None')}</Fact>
      <Fact label="Linked to">{linkedTo(task) ?? unknown('No link')}</Fact>
      <Fact label="Due date">{task.due_date ? formatDate(task.due_date) : unknown('No due date')}</Fact>
    </dl>
  )
}

interface Props {
  row: Task
  onClose: () => void
}

export function TaskDetailDrawer({ row, onClose }: Readonly<Props>) {
  const formId = useId()
  const { detail, history, steps } = useTaskDetail(row)
  const task = detail.data
  const { needsSession } = useTeamAccess()
  const saving = useTaskMutations()
  const moving = useTaskMutations()
  const edit = useDraft(task, taskDraft)
  const [note, setNote] = useState<string | null>(null)
  // The task as it was when the question was asked: that version is the one the answer applies to.
  const [asking, setAsking] = useState<{ step: Step; task: Task } | null>(null)

  const isGone = isNoLongerOpen(detail.error)
  const isBusy = saving.form.busy || moving.form.busy
  const canEdit = task.can_manage && !task.archived_at && !isClosed(task.state)
  const state = taskStates[task.state]

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (isBusy || edit.overlap || !canEdit) return
    setNote(null)
    const input = cleanTask(edit.draft)
    const problem = taskProblem(input, needsSession)
    if (problem) return saving.form.refuse(problem)
    const changes = changesOf(edit.base, input)
    if (Object.keys(changes).length === 0) return saving.form.clear()
    edit.set(input)
    saving.update({ id: task.id, version: edit.version }, changes, () => setNote('The task is saved.'))
  }

  const finish = (saved: Task) => {
    setAsking(null)
    setNote(saved.archived_at ? 'The task is archived.' : `The task is ${taskStates[saved.state].label.toLowerCase()}.`)
  }

  const take = (step: Step) => () => {
    moving.form.clear()
    setNote(null)
    const closesForm = step === 'COMPLETE' || step === 'CANCEL' || step === 'ARCHIVE'
    if (canEdit && edit.isDirty && closesForm) return moving.form.refuse('Save your changes to this task first. This step closes the form, which would lose them.')
    // A coordinator can undo these two with one more click. Anyone else could not take back completing a task.
    const isEasilyUndone = step === 'START' || (step === 'COMPLETE' && task.can_manage)
    if (isEasilyUndone) moving.move(task, { command: step, reason: '' }, finish)
    else setAsking({ step, task })
  }

  const confirm = (reason: string) => {
    if (!asking) return
    if (asking.step === 'ARCHIVE') moving.archive(asking.task, reason, finish)
    else if (asking.step === 'RESTORE') moving.restore(asking.task, finish)
    else moving.move(asking.task, { command: asking.step, reason }, finish)
  }

  return (
    <SidePanel
      open
      onClose={() => !isBusy && onClose()}
      title={task.title}
      subtitle={linkedTo(task) ?? undefined}
      width="max-w-lg"
      footer={
        <>
          <Button disabled={isBusy} onClick={onClose}>
            Close
          </Button>
          {canEdit && !isGone && (
            <Button type="submit" form={formId} variant="primary" disabled={isBusy || edit.overlap !== null}>
              {saving.form.busy ? 'Saving…' : 'Save changes'}
            </Button>
          )}
        </>
      }
    >
      {isGone ? (
        <ErrorNote message={TASK_WORDS.closed} />
      ) : (
        <div className="space-y-6">
          <section aria-label="Progress" className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-sm text-ink-soft">
              <StatusPill label={state.label} tone={state.tone} />
              {task.is_overdue && <StatusPill label="Overdue" tone="bg-danger/10 text-danger" />}
              {task.completed_at && <span>Done on {formatDate(task.completed_at)}</span>}
              {task.archived_at && (
                <span>
                  Archived on {formatDate(task.archived_at)}: {task.archive_reason}
                </span>
              )}
            </div>
            <SavedNote message={note} />
            {!asking && <ErrorNote message={moving.form.error} />}
            <div className="flex flex-wrap gap-2">
              {task.allowed_commands.map((command) => (
                <Button key={command} size="sm" disabled={isBusy} onClick={take(command)}>
                  {taskCommandLabels[command]}
                </Button>
              ))}
              {task.can_manage && (
                <Button size="sm" disabled={isBusy} onClick={take(task.archived_at ? 'RESTORE' : 'ARCHIVE')}>
                  {task.archived_at ? 'Restore' : 'Archive'}
                </Button>
              )}
            </div>
          </section>

          {canEdit ? (
            <form id={formId} noValidate onSubmit={submit} className="space-y-4">
              <EditNotice edit={edit} form={saving.form} />
              <TaskFields task={task} draft={edit.draft} disabled={isBusy} set={edit.set} />
            </form>
          ) : (
            <TaskFacts task={task} />
          )}

          <section aria-labelledby={`${formId}-history`} className="space-y-2">
            <h3 id={`${formId}-history`} className={labelClass}>
              History
            </h3>
            {history.isError ? (
              <LoadFailure message="The history could not be loaded." retry={history.refetch} busy={history.isFetching} />
            ) : (
              <>
                {!history.isPending && steps.length === 0 && <p className="text-sm text-ink-soft">No changes recorded since this task was set up.</p>}
                <ol className="space-y-2 text-sm text-ink">
                  {steps.map((step) => (
                    <li key={step.id}>
                      <span className="font-medium">{historyLine(step)}</span>
                      <span className="text-ink-soft">
                        {' '}
                        by {step.actor_name}, {formatDateTime(step.occurred_at)}
                      </span>
                      {step.reason && <span className="block text-ink-soft">Reason: {step.reason}</span>}
                    </li>
                  ))}
                </ol>
                <LoadMore list={history} what="history" />
              </>
            )}
          </section>
        </div>
      )}
      <ConfirmActionDialog
        asking={asking && confirmationOf(asking.step, asking.task)}
        form={moving.form}
        onConfirm={confirm}
        onClose={() => setAsking(null)}
      />
      {saving.form.modal}
      {moving.form.modal}
    </SidePanel>
  )
}
