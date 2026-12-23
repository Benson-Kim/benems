/**
 * In-memory state that belongs to one signed-in person (cached records, object URLs, step-up
 * windows, toasts, previews) registers a clear function here. Every session change runs them all,
 * so nothing from the previous person survives into the next session in the same tab.
 */
const teardowns = new Map<string, () => void>()

export function registerSessionTeardown(name: string, clear: () => void): void {
  teardowns.set(name, clear)
}

export function runSessionTeardown(): void {
  for (const clear of [...teardowns.values()]) {
    try {
      clear()
    } catch {
      // One failing cleanup must not leave the rest of the previous session in memory.
    }
  }
}
