import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

/**
 * Keeps a dialog mounted after `open` turns false, so it can play its exit animation.
 * Call `done` when that animation ends; reopening during the exit simply plays the entrance again.
 */
export function usePresence(open: boolean) {
  const [mounted, setMounted] = useState(open)
  if (open && !mounted) setMounted(true)
  const closing = mounted && !open
  const openRef = useRef(open)

  useLayoutEffect(() => {
    openRef.current = open
  }, [open])

  // Safety net: unmount even if animationend never fires (e.g. background tab, test DOM, or skipped animation).
  useEffect(() => {
    if (!closing) return
    const timer = globalThis.setTimeout(() => {
      if (!openRef.current) setMounted(false)
    }, 300)
    return () => globalThis.clearTimeout(timer)
  }, [closing])

  const done = useCallback(() => {
    if (!openRef.current) setMounted(false)
  }, [])

  return { mounted: open || mounted, closing, done }
}

/**
 * The last non-null value: a dialog for a record keeps showing it while it animates closed.
 * A value built anew on every draw never settles, so keep what it is built from instead.
 */
export function useKept<T>(value: T | null | undefined): T | null {
  const [kept, setKept] = useState<T | null>(() => value ?? null)
  if (value != null && !Object.is(value, kept)) setKept(() => value)
  return value ?? kept
}
