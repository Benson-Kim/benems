import { useEffect, useState } from 'react'

/** Longer than between the two halves of a double press, and shorter than it takes to read and answer a question. */
const QUIET_MS = 700

/**
 * Tells a press on what a button does now from one that was still meant for what it did before. Each press that comes too
 * soon starts the wait again, so a trembling hand has to rest first, however often it touches the button.
 */
export class DeliberatePress {
  private quietSince = -Infinity
  private meaning: string

  constructor(meaning: string) {
    this.meaning = meaning
  }

  means(meaning: string, at: number) {
    if (meaning === this.meaning) return
    this.meaning = meaning
    this.quietSince = at
  }

  accepts(at: number): boolean {
    if (at - this.quietSince >= QUIET_MS) return true
    this.quietSince = Math.max(this.quietSince, at)
    return false
  }
}

/** For buttons in a place where what a press does changes with `meaning`. Takes the time of the press. */
export function useDeliberatePress(meaning: string) {
  const [press] = useState(() => new DeliberatePress(meaning))
  useEffect(() => press.means(meaning, performance.now()), [press, meaning])
  return (at: number) => press.accepts(at)
}
