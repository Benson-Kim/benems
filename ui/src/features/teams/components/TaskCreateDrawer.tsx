import { useId, useState, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import type { Task, TaskInput } from '../api/types'
import { useTaskMutations } from '../hooks/useTaskMutations'
import { useTeamAccess } from '../hooks/useTeamAccess'
import { cleanTask, taskDraft } from '../model/drafts'
import { taskProblem } from '../model/validation'
import { ErrorNote } from './parts'
import { TaskFields } from './TaskFields'

interface Props {
  onClose: () => void
  onSaved: (saved: Task) => void
}

export function TaskCreateDrawer({ onClose, onSaved }: Readonly<Props>) {
  const formId = useId()
  const { managesOrganization, needsSession } = useTeamAccess()
  const { form, create } = useTaskMutations()
  const [draft, setDraft] = useState<TaskInput>(() => taskDraft(null))

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    const input = cleanTask(draft)
    const problem = taskProblem(input, needsSession) ?? (managesOrganization || input.event_id ? null : 'Choose the event this task is for.')
    if (problem) return form.refuse(problem)
    create(input, onSaved)
  }

  return (
    <SidePanel
      open
      onClose={() => !form.busy && onClose()}
      title="New task"
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            Close
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={form.busy}>
            {form.busy ? 'Saving…' : 'Add task'}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={form.error} />
        <TaskFields task={null} draft={draft} disabled={form.busy} set={(change) => setDraft((current) => ({ ...current, ...change }))} />
      </form>
      {form.modal}
    </SidePanel>
  )
}
