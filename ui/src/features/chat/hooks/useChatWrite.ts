import { useQueryClient, type QueryKey } from '@tanstack/react-query'
import { useWrite } from '@/components/records/useWrite'
import { wordsFor } from '@/lib/records/failures'
import { useChatKeys } from './useChat'

interface Step<T> {
  /** What makes this change this one. */
  intent: readonly unknown[]
  send: () => Promise<T>
  fallback: string
  /** How the record is named in a sentence, for example "report". */
  record?: string
  stepUp?: boolean
  /** Left out, everything about conversations is read again. */
  refresh?: readonly QueryKey[]
  onSaved?: (saved: T) => void
}

/** One form's changes. Each request here is safe to repeat as it is, so none sends a key with it. */
export function useChatWrite(purpose: string) {
  const client = useQueryClient()
  const { all } = useChatKeys()
  const { save, ...form } = useWrite(purpose)

  const run = <T>({ intent, send, fallback, record = 'conversation', stepUp, refresh = [all], onSaved }: Step<T>) => {
    const settle = () => Promise.all(refresh.map((queryKey) => client.invalidateQueries({ queryKey })))
    save<T>({ intent, send, settle, onStale: () => void settle(), fallback, words: wordsFor(record), stepUp }, onSaved)
  }
  return { form, run }
}
