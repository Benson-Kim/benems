import { useEffect, useState } from 'react'

const TYPING_PAUSE_MS = 300

/** What was typed, once the typing pauses, so a search is not sent for every letter. */
export function useSettled(value: string): string {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), TYPING_PAUSE_MS)
    return () => clearTimeout(timer)
  }, [value])
  return settled
}
