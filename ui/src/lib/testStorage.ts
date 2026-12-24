import { vi } from 'vitest'

/** Test helper: replaces localStorage with an in-memory map and returns the map for assertions. */
export function stubMemoryStorage(initial: Record<string, string> = {}): Map<string, string> {
  const storage = new Map(Object.entries(initial))
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => storage.get(k) ?? null,
    setItem: (k: string, v: string) => void storage.set(k, v),
    removeItem: (k: string) => void storage.delete(k),
  })
  return storage
}
