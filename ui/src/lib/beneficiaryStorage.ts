import { isApiMode } from './apiMode'
import { registerSessionTeardown } from './sessionTeardown'

/** The demo record that the mock build seeds with family, education and document data. */
export const DEMO_BENEFICIARY_ID = 'BEN-2025-000123'

/** Only the exact demo ID, and only without a real API, starts with seeded data. */
export function isDemoSeedBeneficiary(key: string | null): boolean {
  return !isApiMode && key === DEMO_BENEFICIARY_ID
}

/** Keys that would reach Object.prototype through a plain-object map. */
const RESERVED_KEYS: ReadonlySet<string> = new Set(['__proto__', 'constructor', 'prototype'])

/** The map key for a record ID, or null when the ID is blank or a reserved prototype key. */
export function recordKey(id: string | null | undefined): string | null {
  const key = typeof id === 'string' ? id.trim() : ''
  if (!key || RESERVED_KEYS.has(key)) return null
  return key
}

/**
 * A prototype-free copy of parsed JSON: arrays and non-objects become an empty map, and reserved
 * or untrimmed keys are dropped, so a tampered entry can never shadow a lookup or pollute a prototype.
 */
export function toSafeMap<V>(raw: unknown): Record<string, V> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return Object.create(null) as Record<string, V>
  const filtered = Object.fromEntries(Object.entries(raw).filter(([key]) => recordKey(key) === key))
  return Object.assign(Object.create(null) as Record<string, V>, filtered)
}

export interface BeneficiaryMapStorage<V> {
  read(): Record<string, V>
  write(map: Record<string, V>): void
  clear(): void
}

/**
 * Per-beneficiary personal data keyed by beneficiary ID. Against the real API the data lives in
 * memory only and is wiped on every session change, so it never outlives the person who loaded it;
 * the demo build keeps it in localStorage so the mock data survives a reload.
 */
export function createBeneficiaryMapStorage<V>(
  storageKey: string,
  options: { onSessionClear?: () => void; persist?: boolean } = {},
): BeneficiaryMapStorage<V> {
  const persist = options.persist ?? !isApiMode
  let memory = toSafeMap<V>(null)

  if (!persist) {
    // Earlier demo sessions in this browser may have left personal data under the same key
    try {
      localStorage.removeItem(storageKey)
    } catch {
      // Storage can be unavailable (private mode, tests); there is nothing to remove then.
    }
  }

  const read = (): Record<string, V> => {
    if (!persist) return toSafeMap<V>(memory)
    try {
      const raw = localStorage.getItem(storageKey)
      return raw ? toSafeMap<V>(JSON.parse(raw)) : toSafeMap<V>(null)
    } catch {
      return toSafeMap<V>(null)
    }
  }

  const write = (map: Record<string, V>) => {
    if (!persist) {
      memory = toSafeMap<V>(map)
      return
    }
    try {
      localStorage.setItem(storageKey, JSON.stringify(toSafeMap<V>(map)))
    } catch {
      // Quota or private-mode failures leave the previous value in place.
    }
  }

  const clear = () => {
    memory = toSafeMap<V>(null)
    if (!persist) return
    try {
      localStorage.removeItem(storageKey)
    } catch {
      // Storage access can fail in private mode; the in-memory copy is already gone.
    }
  }

  registerSessionTeardown(storageKey, () => {
    if (persist) return
    memory = toSafeMap<V>(null)
    options.onSessionClear?.()
  })

  return { read, write, clear }
}

/** A short random record ID with the given prefix. */
export function makeRecordId(prefix: string): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID().slice(0, 8)}`
  }
  const bytes = new Uint8Array(4)
  crypto.getRandomValues(bytes)
  return `${prefix}-${Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')}`
}
