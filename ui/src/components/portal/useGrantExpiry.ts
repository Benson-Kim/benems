import { useEffect, useReducer } from 'react'
import { grantIsLive } from '@/lib/permissions'

/** The longest delay a browser timer honours; a longer one fires at once. */
export const MAX_TIMER_MS = 2_147_483_647

/** Milliseconds until the grant lapses, capped to a valid timer delay; null when it never lapses or already has. */
export function grantExpiryDelay(grantExpiresAt: string | null | undefined, nowMs: number): number | null {
  if (grantExpiresAt === null || grantExpiresAt === undefined) return null
  const at = Date.parse(grantExpiresAt)
  if (Number.isNaN(at) || at <= nowMs) return null
  return Math.min(at - nowMs, MAX_TIMER_MS)
}

/**
 * True once the grant has lapsed, re-rendering at the moment it does so an open page closes
 * without waiting for a click. An unreadable date counts as lapsed. A grant further away than
 * the timer limit re-arms when the capped timer fires.
 */
export function useGrantExpiry(grantExpiresAt: string | null | undefined, now: () => number = Date.now): boolean {
  const [tick, wake] = useReducer((n: number) => n + 1, 0)
  const expired = !grantIsLive(grantExpiresAt, new Date(now()))
  useEffect(() => {
    if (expired) return
    const delay = grantExpiryDelay(grantExpiresAt, now())
    if (delay === null) return
    const timer = setTimeout(wake, delay)
    return () => clearTimeout(timer)
  }, [grantExpiresAt, expired, tick, now])
  return expired
}
