import { useCallback, useRef, useState } from 'react'

/**
 * A same-frame lock: a second click or Enter before React re-renders cannot start a second
 * submission, because the ref flips synchronously where state would not.
 */
export function useSubmitLock() {
  const locked = useRef(false)
  const [busy, setBusy] = useState(false)
  const run = useCallback(async <T,>(task: () => Promise<T>): Promise<T | undefined> => {
    if (locked.current) return undefined
    locked.current = true
    setBusy(true)
    try {
      return await task()
    } finally {
      locked.current = false
      setBusy(false)
    }
  }, [])
  /** For synchronous saves: true when this call may proceed. Keep the lock on success (the page navigates away); release it on failure. */
  const claim = useCallback((): boolean => {
    if (locked.current) return false
    locked.current = true
    setBusy(true)
    return true
  }, [])
  const release = useCallback(() => {
    locked.current = false
    setBusy(false)
  }, [])
  return { run, busy, claim, release }
}
