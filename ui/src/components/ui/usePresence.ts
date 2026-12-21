import { useState } from 'react'

/**
 * Keeps a dialog mounted after `open` turns false, so it can play its exit animation.
 * Call `done` when that animation ends; reopening during the exit simply plays the entrance again.
 */
export function usePresence(open: boolean) {
  const [mounted, setMounted] = useState(open)
  if (open && !mounted) setMounted(true)
  return { mounted: open || mounted, closing: mounted && !open, done: () => setMounted(false) }
}

/** The last non-null value: a dialog for a record keeps showing it while it animates closed. */
export function useKept<T>(value: T | null | undefined): T | null {
  const [kept, setKept] = useState<T | null>(value ?? null)
  if (value != null && value !== kept) setKept(value)
  return value ?? kept
}
