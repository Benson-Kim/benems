import { useState } from 'react'
import { shown } from './formErrors'
import { useSubmitLock } from './useSubmitLock'

interface Answer<T> {
  search: string
  rows: T[] | null
  problem: string | null
}

const wantedOf = (typed: string) => typed.trim().replace(/\s+/g, ' ')

/** An answer counts only for the text it was asked with, so one that arrives late is never shown for another text. */
export const answerTo = <T,>(answer: Answer<T> | null, typed: string): Answer<T> | null => (answer?.search === wantedOf(typed) ? answer : null)

interface Options<T> {
  send: (search: string) => Promise<T[]>
  problemOf: (search: string) => string | null
  fallback: string
}

/** A search the server records and limits, so it runs when asked for and never while typing. */
export function useAskedSearch<T>({ send, problemOf, fallback }: Options<T>) {
  const [search, setSearch] = useState('')
  const [answer, setAnswer] = useState<Answer<T> | null>(null)
  const { run, busy } = useSubmitLock()
  const current = answerTo(answer, search)

  const find = () => {
    const wanted = wantedOf(search)
    const problem = problemOf(wanted)
    if (problem) return setAnswer({ search: wanted, rows: null, problem })
    if (current?.rows) return
    void run(async () => setAnswer({ search: wanted, rows: await send(wanted), problem: null })).catch((err: unknown) =>
      setAnswer({ search: wanted, rows: null, problem: shown(err, fallback) }),
    )
  }
  const reset = () => {
    setSearch('')
    setAnswer(null)
  }
  return { search, setSearch, find, reset, busy, found: current?.rows ?? null, error: current?.problem ?? null }
}
