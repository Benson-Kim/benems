import { useCallback, useRef, useState } from 'react'

const hex = (bytes: Uint8Array) => Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')

/** A 128-bit random key from the platform's cryptographic generator. */
export function newIdempotencyKey(): string {
  if (typeof crypto === 'undefined') throw new Error('A secure random number generator is required.')
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  return hex(crypto.getRandomValues(new Uint8Array(16)))
}

/**
 * One key per user intent: every retry of the same save sends the same key, so the server applies
 * it once. Call `renew` after the save succeeds or the person starts a different change.
 */
export function useIntentIdempotencyKey(): { key: string; renew: () => void } {
  const [key, setKey] = useState(newIdempotencyKey)
  const renew = useCallback(() => setKey(newIdempotencyKey()), [])
  return { key, renew }
}

/**
 * One key per distinct intent on a list (for example one row and one decision), kept across
 * retries of that intent and dropped once it succeeds, so two rows never share a key.
 */
export function useKeyedIdempotency(): {
  keyFor: (intent: string) => string
  done: (intent: string) => void
  /** Sends one intent under its key, and drops the key once the server has accepted it. */
  sendOnce: <T>(intent: readonly unknown[], send: (idempotencyKey: string) => Promise<T>) => Promise<T>
} {
  const keys = useRef(new Map<string, string>())
  const keyFor = useCallback((intent: string) => {
    const existing = keys.current.get(intent)
    if (existing) return existing
    const created = newIdempotencyKey()
    keys.current.set(intent, created)
    return created
  }, [])
  const done = useCallback((intent: string) => {
    keys.current.delete(intent)
  }, [])
  const sendOnce = useCallback(
    async <T>(intent: readonly unknown[], send: (idempotencyKey: string) => Promise<T>): Promise<T> => {
      const name = JSON.stringify(intent)
      const result = await send(keyFor(name))
      done(name)
      return result
    },
    [keyFor, done],
  )
  return { keyFor, done, sendOnce }
}
