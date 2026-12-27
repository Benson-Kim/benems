import { useQueryClient } from '@tanstack/react-query'
import { useWrite } from '@/components/records/useWrite'
import type { FailureWords } from '@/lib/records/failures'
import type { ChangeOptions, WriteOptions } from '../api/types'
import { useWorkspacesKeys } from './queries'

interface Step<T> {
  intent: readonly unknown[]
  fallback: string
  words: FailureWords
  stepUp?: boolean
  onSaved?: (saved: T) => void
}

/** One form's changes to a committee. A seat or a vote changes more than the row it is on, so all of it is read again. */
export function useWorkspacesWrite(purpose: string) {
  const client = useQueryClient()
  const { all } = useWorkspacesKeys()
  const { save, ...form } = useWrite(purpose)
  const refresh = () => client.invalidateQueries({ queryKey: all })

  const add = <T>(step: Step<T>, send: (options: WriteOptions) => Promise<T>) =>
    save<T>(
      {
        intent: step.intent,
        send: (key) => send({ key }),
        settle: refresh,
        onStale: () => void refresh(),
        fallback: step.fallback,
        words: step.words,
        stepUp: step.stepUp,
      },
      step.onSaved,
    )

  const change = <T>({ id, version }: { id: string; version: number }, step: Step<T>, send: (options: ChangeOptions) => Promise<T>) =>
    add({ ...step, intent: [id, version, ...step.intent] }, ({ key }) => send({ key, version }))

  return { form, add, change }
}
