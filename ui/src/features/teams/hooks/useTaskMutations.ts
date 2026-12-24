import { useQueryClient } from '@tanstack/react-query'
import { teamsApi } from '../api/teamsApi'
import type { Task, TaskInput, TaskStep } from '../api/types'
import { TASK_WORDS } from '../model/errors'
import { keepSaved, refreshAround, reload } from './refresh'
import { useTeamsKeys } from './useTeamsKeys'
import { useWrite } from './useWrite'

type Ref = Pick<Task, 'id' | 'version'>
type Done = (saved: Task) => void

/** Changes to one task. Each form or dialog uses its own. */
export function useTaskMutations() {
  const client = useQueryClient()
  const keys = useTeamsKeys()
  const { save, ...form } = useWrite('change this task')

  const keep = async (saved: Task) => {
    await keepSaved(client, keys, keys.task(saved.id), saved)
    void client.invalidateQueries({ queryKey: keys.taskHistory(saved.id) })
  }

  const change = (
    { id, version }: Ref,
    intent: readonly unknown[],
    send: (options: { key: string; version: number }) => Promise<Task>,
    fallback: string,
    onSaved?: Done,
  ) =>
    save(
      {
        intent: [id, version, ...intent],
        send: (key) => send({ key, version }),
        settle: keep,
        onStale: () => {
          reload(client, keys, keys.task(id))
          void client.invalidateQueries({ queryKey: keys.taskHistory(id) })
        },
        fallback,
        words: TASK_WORDS,
      },
      onSaved,
    )

  return {
    form,
    create: (input: TaskInput, onSaved?: Done) =>
      save(
        {
          intent: ['create', input],
          send: (key) => teamsApi.createTask(input, { key }),
          settle: keep,
          onStale: () => refreshAround(client, keys),
          fallback: 'The task could not be added. Try again.',
          words: TASK_WORDS,
        },
        onSaved,
      ),
    update: (ref: Ref, changes: Partial<TaskInput>, onSaved?: Done) =>
      change(ref, ['update', changes], (options) => teamsApi.updateTask(ref.id, changes, options), 'The task could not be saved. Try again.', onSaved),
    move: (ref: Ref, step: TaskStep, onSaved?: Done) =>
      change(ref, ['move', step], (options) => teamsApi.moveTask(ref.id, step, options), 'The task could not be changed. Try again.', onSaved),
    archive: (ref: Ref, reason: string, onSaved?: Done) =>
      change(ref, ['archive', reason], (options) => teamsApi.archiveTask(ref.id, reason, options), 'The task could not be archived. Try again.', onSaved),
    restore: (ref: Ref, onSaved?: Done) =>
      change(ref, ['restore'], (options) => teamsApi.restoreTask(ref.id, options), 'The task could not be restored. Try again.', onSaved),
  }
}
