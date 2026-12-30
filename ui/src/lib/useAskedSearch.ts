import { useEffect, useRef, useState } from 'react'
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
  // What was asked for last. Asked during another search, it runs right after that one
  const waiting = useRef<string | null>(null)
  // Apart from the answers, so that one arriving late does not take the message away
  const [refusal, setRefusal] = useState<Answer<T> | null>(null)
  const current = answerTo(answer, search)

  // Nobody is left to read the answer once the form is closed
  useEffect(
    () => () => {
      waiting.current = null
    },
    [],
  )

  const find = () => {
    const wanted = wantedOf(search)
    const problem = problemOf(wanted)
    setRefusal(problem ? { search: wanted, rows: null, problem } : null)
    waiting.current = problem || current?.rows ? null : wanted
    void run(async () => {
      while (waiting.current !== null) {
        const asked = waiting.current
        try {
          setAnswer({ search: asked, rows: await send(asked), problem: null })
        } catch (err) {
          setAnswer({ search: asked, rows: null, problem: shown(err, fallback) })
        }
        if (waiting.current === asked) waiting.current = null
      }
    })
  }
  const reset = () => {
    waiting.current = null
    setSearch('')
    setAnswer(null)
    setRefusal(null)
  }
  return { search, setSearch, find, reset, busy, found: current?.rows ?? null, error: (answerTo(refusal, search) ?? current)?.problem ?? null }
}
