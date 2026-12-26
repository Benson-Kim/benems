import { useQueryClient, type QueryClient, type QueryKey } from '@tanstack/react-query'
import { useWrite } from '@/components/records/useWrite'
import type { FailureWords } from '@/lib/records/failures'
import type { MissionsKeys } from '../api/keys'
import type { ChangeOptions, WriteOptions } from '../api/types'
import { useMissionsKeys } from './useMissionsKeys'

/** Lists on other pages that show events, or who works on them. */
const ELSEWHERE = ['teams', 'team', 'tasks', 'volunteers', 'volunteer-summary', 'events', 'event', 'missions', 'mission', 'dashboard', 'dashboard-summary', 'messages']

function refreshAll(client: QueryClient, keys: MissionsKeys) {
  void client.invalidateQueries({ queryKey: keys.all })
  for (const name of ELSEWHERE) void client.invalidateQueries({ queryKey: [name] })
}

export type Saved<T> = (saved: T) => void

export interface Ref {
  id: string
  version: number
}

interface Step<T> {
  intent: readonly unknown[]
  fallback: string
  words: FailureWords
  stepUp?: boolean
  /** Where the answer itself is shown at once, before anything is read again. */
  shownAt?: (saved: T) => QueryKey
  onSaved?: Saved<T>
}

/** One form's changes to a programme. Any of them can alter its revision and readiness, so all of it is read again. */
export function useMissionsWrite(purpose: string) {
  const client = useQueryClient()
  const keys = useMissionsKeys()
  const { save, ...form } = useWrite(purpose)

  const add = <T>(step: Step<T>, send: (options: WriteOptions) => Promise<T>) =>
    save<T>(
      {
        intent: step.intent,
        send: (key) => send({ key }),
        settle: async (saved) => {
          // A read already on its way could bring the older record back.
          await client.cancelQueries({ queryKey: keys.all })
          if (step.shownAt) client.setQueryData(step.shownAt(saved), saved)
          refreshAll(client, keys)
        },
        onStale: () => refreshAll(client, keys),
        fallback: step.fallback,
        words: step.words,
        stepUp: step.stepUp,
      },
      step.onSaved,
    )

  const change = <T>({ id, version }: Ref, step: Step<T>, send: (options: ChangeOptions) => Promise<T>) =>
    add({ ...step, intent: [id, version, ...step.intent] }, ({ key }) => send({ key, version }))

  return { keys, form, add, change }
}
