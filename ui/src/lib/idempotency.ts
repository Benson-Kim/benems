import { useCallback, useState } from 'react'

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
