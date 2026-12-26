import { useCallback } from 'react'
import { useQueryClient, type QueryKey } from '@tanstack/react-query'
import type { FailureWords } from '../model/errors'
import { useWrite } from './useWrite'

interface Change<T> {
  /** Everything that makes this change this change, so a retry of it reuses its key. */
  intent: readonly unknown[]
  send: (key: string) => Promise<T>
  onSaved?: (saved: T) => void
  stepUp?: boolean
}

/**
 * Saves that reload `touched`, every list the change can alter, before they report success. A row on screen
 * then always carries the version its next change has to name.
 */
export function useFinanceWrite(purpose: string, words: FailureWords, touched: QueryKey) {
  const client = useQueryClient()
  const { save, ...form } = useWrite(purpose)
  const change = useCallback(
    <T>({ intent, send, onSaved, stepUp }: Change<T>) => {
      const reload = async () => {
        await client.cancelQueries({ queryKey: touched })
        await client.invalidateQueries({ queryKey: touched })
      }
      save({ intent, send, settle: reload, onStale: () => void reload(), fallback: 'This could not be saved. Try again.', words, stepUp }, onSaved)
    },
    [client, save, touched, words],
  )
  return { form, change }
}
