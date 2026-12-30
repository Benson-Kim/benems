import { useCallback, useContext, useState } from 'react'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { AccessBudgetExceededError, StepUpRequiredError } from '@/lib/errors'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { useSubmitLock } from '@/lib/useSubmitLock'
import { CASE_WORDS, failureOf, type Failure, type FailureWords } from '../model/errors'
import { PanelActivityContext } from './panelActivity'

export interface Write<T> {
  /** Everything that makes this change this change. The same content retried reuses its key; anything else gets a new one. */
  intent: unknown
  send: (key: string) => Promise<T>
  /** Brings what is on screen up to date with what was saved. */
  settle: (saved: T) => Promise<unknown>
  /** Runs when the record on screen turned out to be out of date. */
  onStale: () => void
  fallback: string
  stepUp?: boolean
  words?: FailureWords
}

/**
 * One form's saves: a lock against double submission, a key per change, the step-up check and its
 * own failure message. Each section uses its own, so one form's error never shows on another.
 * Render `modal` once.
 */
export function useWrite(purpose: string) {
  const { keyFor, done } = useKeyedIdempotency()
  const { run, busy } = useSubmitLock()
  const { requireStepUp, prompt, failure: gateFailure, clearFailure } = useStepUpGate(purpose)
  const { track, notify } = useContext(PanelActivityContext)
  const [failure, setFailure] = useState<Failure | null>(null)

  const save = useCallback(
    <T>(write: Write<T>, onSaved?: (saved: T) => void) => {
      const intent = JSON.stringify(write.intent)
      // Here rather than in the attempt, which may first wait for the identity check
      setFailure(null)
      const attempt = () =>
        run(async () => {
          notify(null)
          const saved = await track(write.send(keyFor(intent)))
          done(intent)
          onSaved?.(saved)
          await write.settle(saved)
        }).catch((err: unknown) => {
          // The gate asks for the check and tries again, so this one is not a failure to show yet.
          if (err instanceof StepUpRequiredError && !(err instanceof AccessBudgetExceededError)) throw err
          const failed = failureOf(err, write.fallback, write.words ?? CASE_WORDS)
          setFailure(failed)
          if (failed.kind === 'stale' || failed.kind === 'closed') {
            notify(failed.message)
            write.onStale()
          }
        })
      requireStepUp(attempt, { askFirst: write.stepUp === true })
    },
    [run, keyFor, done, requireStepUp, track, notify],
  )

  const refuse = useCallback((message: string) => setFailure({ kind: 'rule', message }), [])
  const clear = useCallback(() => {
    setFailure(null)
    clearFailure()
  }, [clearFailure])

  return {
    save,
    busy,
    error: failure?.message ?? gateFailure,
    /** The record moved on, so what was about to be confirmed needs reading again first. */
    isOutdated: failure?.kind === 'stale' || failure?.kind === 'closed',
    refuse,
    clear,
    modal: prompt,
  }
}

export type FormWrite = Omit<ReturnType<typeof useWrite>, 'save'>
