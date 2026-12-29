import { useEffect, useState, type MouseEvent } from 'react'

/** Longer than between the two halves of a double press, and shorter than it takes to read and answer a question. */
const QUIET_MS = 700

/**
 * Tells a press on what a button does now from one that was still meant for what it did before. Each press that comes too
 * soon starts the wait again, so a trembling hand has to rest first, however often it touches the button.
 */
export class DeliberatePress {
  private quietSince = -Infinity

  changed(at: number) {
    this.quietSince = at
  }

  accepts(at: number): boolean {
    if (at - this.quietSince >= QUIET_MS) return true
    this.quietSince = Math.max(this.quietSince, at)
    return false
  }
}

/** For a button that stays in place while what it does changes with `meaning`. */
export function useDeliberatePress(meaning: string) {
  const [press] = useState(() => new DeliberatePress())
  useEffect(() => press.changed(performance.now()), [press, meaning])
  // The time of the touch itself, which a slow phone may only get to much later
  return (event: MouseEvent) => {
    if (!press.accepts(event.timeStamp)) event.preventDefault()
  }
}
