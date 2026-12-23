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

const APP_STORAGE_PREFIX = 'benems.'

/** Removes this app's tab-scoped entries only; other apps on the same origin keep theirs. */
export function clearAppSessionStorage(storage: Storage | undefined = globalThis.sessionStorage): void {
  try {
    if (!storage) return
    const doomed: string[] = []
    for (let i = 0; i < storage.length; i += 1) {
      const key = storage.key(i)
      if (key !== null && key.startsWith(APP_STORAGE_PREFIX)) doomed.push(key)
    }
    for (const key of doomed) storage.removeItem(key)
  } catch {
    // Storage may be unavailable (private browsing, tests).
  }
}
