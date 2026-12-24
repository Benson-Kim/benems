import { apiMode, createApiStore, isApiMode, type AsyncStore, type MutationOptions } from './apiClient'
import { UserFacingError } from './errors'
import { assertAllowed } from './permissions'
import { signedInUser } from './session'
import { registerSessionTeardown } from './sessionTeardown'
import { ConflictError, NotFoundError, isStoredRecord, type Draft, type EditStamp, type StoredRecord } from './storeTypes'

export { ConflictError, NotFoundError, isStoredRecord, type Draft, type EditStamp, type StoredRecord }

export interface MockStore<T extends StoredRecord> {
  readonly key: string
  list(): readonly T[]
  get(id: string): T | null
  create(draft: Draft<T>): T
  update(id: string, version: number, changes: Partial<Draft<T>>): T
  archive(id: string, version: number, reason: string): T
  restore(id: string, version: number): T
  remove(id: string, version: number): void
  hydrate(): Promise<readonly T[]>
  refresh(): Promise<readonly T[]>
  refreshOne(id: string, signal?: AbortSignal): Promise<T | null>
  /** Keeps rows that a paged read returned, so later actions on them know the record. Server-backed stores only. */
  remember(rows: readonly T[]): void
  createAsync(draft: Draft<T>, options?: MutationOptions): Promise<T>
  updateAsync(id: string, version: number, changes: Partial<Draft<T>>, options?: MutationOptions): Promise<T>
  archiveAsync(id: string, version: number, reason: string, options?: MutationOptions): Promise<T>
  restoreAsync(id: string, version: number, options?: MutationOptions): Promise<T>
  removeAsync(id: string, version: number, options?: MutationOptions): Promise<void>
  subscribe(listener: () => void): () => void
}

interface StoreOptions<T extends StoredRecord> {
  key: string
  revision: number
  seed: readonly T[]
  nextId: (taken: ReadonlySet<string>) => string
  now?: () => string
  editor?: () => string
  /** Optional override for tests (defaults to createApiStore(key) when isApiMode is true). */
  apiStore?: AsyncStore<T> | null
  /** Used instead of the generic client against the real server, where this record has its own contract. */
  serverStore?: AsyncStore<T>
  /** The server lists only part of the collection, so a refresh keeps the other records already opened. */
  serverListIsPartial?: boolean
  /** The server assigns ids, so creates send the draft without computing one. Defaults to true against the real server. */
  serverAssignsIds?: boolean
}

interface Stored<T> {
  revision: number
  records: T[]
  retired?: string[]
}

export interface HydrationResult {
  ok: boolean
  failedKeys: string[]
  message: string | null
}

const storagePrefix = 'benems.mock.'
const extraStorageKeys = [
  'benems.beneficiaryProfile.v1',
  'benems.education.v2',
  'benems.family.v1',
  'benems.statusHistory.v1',
] as const
const resets = new Map<string, () => void>()
const memoryClears = new Set<() => void>()

/** Empties every server-backed store's in-memory records, so the next person in this tab never sees them. */
export function clearAllInMemoryStores() {
  for (const clear of [...memoryClears]) clear()
}

registerSessionTeardown('record-stores', clearAllInMemoryStores)
const hydrators = new Map<string, () => Promise<readonly StoredRecord[]>>()
const refreshers = new Map<string, () => Promise<readonly StoredRecord[]>>()

export function registerMockReset(key: string, reset: () => void) {
  resets.set(key, reset)
}

function readStored<T extends StoredRecord>(key: string, revision: number): Stored<T> | null {
  try {
    const raw = localStorage.getItem(storagePrefix + key)
    if (!raw) return null
    const stored = JSON.parse(raw) as Partial<Stored<T>> | null
    if (!stored || stored.revision !== revision || !Array.isArray(stored.records)) return null
    if (!stored.records.every(isStoredRecord)) return null
    if (
      stored.retired !== undefined &&
      (!Array.isArray(stored.retired) || !stored.retired.every((id) => typeof id === 'string' && id.trim().length > 0))
    ) {
      return null
    }
    return { revision, records: stored.records, retired: stored.retired }
  } catch {
    return null
  }
}

function writeStored<T>(key: string, stored: Stored<T> | null) {
  try {
    if (stored) localStorage.setItem(storagePrefix + key, JSON.stringify(stored))
    else localStorage.removeItem(storagePrefix + key)
  } catch {
    return
  }
}

function cloneRecords<T>(items: readonly T[]): T[] {
  if (typeof structuredClone === 'function') return structuredClone([...items])
  return JSON.parse(JSON.stringify(items)) as T[]
}

export function createMockStore<T extends StoredRecord>({
  key,
  revision,
  seed,
  nextId,
  now = () => new Date().toISOString(),
  editor = () => signedInUser.name,
  apiStore,
  serverStore,
  serverListIsPartial = false,
  serverAssignsIds = apiMode === 'api',
}: StoreOptions<T>): MockStore<T> {
  const ownServerStore = apiMode === 'api' && apiStore === undefined ? serverStore : undefined
  const remote: AsyncStore<T> | null = apiStore !== undefined ? apiStore : (ownServerStore ?? (isApiMode ? createApiStore<T>(key) : null))
  const stored = remote ? null : readStored<T>(key, revision)
  let records: T[] = remote ? [] : (stored?.records ?? cloneRecords(seed))
  let retired: string[] = remote ? [] : (stored?.retired ?? [])
  let hydrated = !remote
  let inflightFetch: Promise<readonly T[]> | null = null
  let createQueue: Promise<unknown> = Promise.resolve()
  let epoch = 0
  // One controller per session: signing out aborts the reads still running for the previous person
  let sessionReads = new AbortController()
  const listeners = new Set<() => void>()

  const notify = () => {
    for (const listener of [...listeners]) listener()
  }

  const handleStorageEvent = (event: StorageEvent) => {
    if (remote) return
    if (event.key !== null && event.key !== storagePrefix + key) return
    const nextStored = readStored<T>(key, revision)
    epoch += 1
    records = nextStored?.records ?? cloneRecords(seed)
    retired = nextStored?.retired ?? []
    notify()
  }

  const clearInMemoryCache = () => {
    if (!remote) return
    sessionReads.abort()
    sessionReads = new AbortController()
    // A fetch that settles anyway checks the epoch and drops its rows
    epoch += 1
    records = []
    retired = []
    hydrated = false
    inflightFetch = null
    createQueue = Promise.resolve()
    notify()
  }
  memoryClears.add(clearInMemoryCache)

  resets.set(key, () => {
    epoch += 1
    records = remote ? [] : cloneRecords(seed)
    retired = []
    hydrated = !remote
    inflightFetch = null
    if (!remote) writeStored(key, null)
    notify()
  })

  const save = (next: T[]) => {
    records = next
    if (!remote) writeStored(key, { revision, records: next, retired })
    notify()
  }

  const find = (id: string) => records.find((r) => r.id === id) ?? null

  const current = (id: string, version: number) => {
    const record = find(id)
    if (!record || record.version !== version) throw new ConflictError(record)
    return record
  }

  const stampFor = (version: number): EditStamp => ({ by: editor(), at: now(), version })

  const replace = (record: T, next: T) => {
    const version = record.version + 1
    const saved = { ...next, id: record.id, version, edited: stampFor(version) }
    save(records.map((r) => (r.id === record.id ? saved : r)))
    return saved
  }

  const upsert = (record: T) => {
    const exists = records.some((r) => r.id === record.id)
    save(exists ? records.map((r) => (r.id === record.id ? record : r)) : [...records, record])
  }

  /** Adds rows read elsewhere; a row keeps details that only its own page loads. */
  const remember = (rows: readonly T[]) => {
    if (!remote) return
    const incoming = new Map(rows.map((r) => [r.id, r]))
    const kept = records.map((r) => {
      const row = incoming.get(r.id)
      incoming.delete(r.id)
      return row ? { ...r, ...row } : r
    })
    save([...kept, ...incoming.values()])
  }

  const fetchAll = async (): Promise<readonly T[]> => {
    if (!remote) return records
    const startedEpoch = epoch
    const rows = await remote.list(undefined, sessionReads.signal)
    if (startedEpoch !== epoch) return records
    hydrated = true
    if (serverListIsPartial && ownServerStore) remember(rows)
    else save(rows)
    return records
  }

  /** Coalesces concurrent list GETs so simultaneous callers share a single network round-trip. */
  const refresh = (): Promise<readonly T[]> => {
    if (!remote) return Promise.resolve(records)
    if (!inflightFetch) {
      const pending = fetchAll().finally(() => {
        if (inflightFetch === pending) inflightFetch = null
      })
      inflightFetch = pending
    }
    return inflightFetch
  }

  const hydrate = (): Promise<readonly T[]> => {
    if (!remote || hydrated) return Promise.resolve(records)
    return refresh()
  }

  const refreshOne = async (id: string, signal?: AbortSignal): Promise<T | null> => {
    if (!remote) return find(id)
    const startEpoch = epoch
    const found = await remote.get(id, signal ? AbortSignal.any([sessionReads.signal, signal]) : sessionReads.signal)
    if (startEpoch === epoch) {
      if (found) upsert(found)
      else save(records.filter((r) => r.id !== id))
    }
    return found
  }

  /**
   * Reconciles local cache on 409 ConflictError:
   * - If the 409 response carries a valid StoredRecord, upserts it immediately.
   * - If the server returned 409 with an error envelope (no record body), fetches the live
   *   record via refreshOne(id) so callers (useStaleSave / retry) always see the real server state.
   */
  const reconcileConflict = async (id: string, err: unknown, startEpoch: number): Promise<never> => {
    if (err instanceof ConflictError) {
      if (isStoredRecord(err.current)) {
        if (startEpoch === epoch) upsert(err.current as T)
        throw err
      }
      if (startEpoch !== epoch) {
        throw new UserFacingError('Data was reset before this save completed.')
      }
      let fresh: T | null
      try {
        fresh = await refreshOne(id)
      } catch (refreshErr) {
        if (refreshErr instanceof UserFacingError) throw refreshErr
        throw new UserFacingError(
          'This record changed while you were editing, and the latest version could not be loaded. Try again.',
          { retryable: true },
        )
      }
      if (startEpoch !== epoch) {
        throw new UserFacingError('Data was reset before this save completed.')
      }
      throw new ConflictError(fresh)
    }
    throw err
  }

  const syncCreate = (draft: Draft<T>): T => {
    const taken = new Set([...records.map((r) => r.id), ...retired])
    const id = nextId(taken)
    if (taken.has(id)) throw new Error(`${id} is already in use`)
    const record = { ...draft, id, version: 1, archivedAt: null, archiveReason: undefined, edited: stampFor(1) } as T
    save([...records, record])
    return record
  }

  const syncUpdate = (id: string, version: number, changes: Partial<Draft<T>>): T => {
    const record = current(id, version)
    return replace(record, {
      ...record,
      ...changes,
      archivedAt: record.archivedAt,
      archiveReason: record.archiveReason,
    })
  }

  const syncArchive = (id: string, version: number, reason: string): T => {
    const record = current(id, version)
    if (record.archivedAt) throw new UserFacingError('This record is already archived.')
    const archiveReason = reason.trim()
    if (!archiveReason) throw new UserFacingError('Give a reason for archiving this record.')
    return replace(record, { ...record, archivedAt: now(), archiveReason })
  }

  const syncRestore = (id: string, version: number): T => {
    const record = current(id, version)
    if (!record.archivedAt) throw new UserFacingError('This record is not archived.')
    return replace(record, { ...record, archivedAt: null, archiveReason: undefined })
  }

  const syncRemove = (id: string, version: number): void => {
    const record = current(id, version)
    if (!record.archivedAt) throw new UserFacingError('Archive this record before deleting it.')
    retired = [...retired, id]
    save(records.filter((r) => r.id !== id))
  }

  /** The sync methods only write the local cache; in API mode that would skip the server, so they refuse. */
  const localOnly = <A extends unknown[], R>(fn: (...args: A) => R) => (...args: A): R => {
    if (remote !== null) {
      throw new UserFacingError('This change must be saved through the server. Reload the page and try again.')
    }
    return fn(...args)
  }

  const store: MockStore<T> = {
    key,
    list: () => records,
    get: find,
    create: localOnly(syncCreate),
    update: localOnly(syncUpdate),
    archive: localOnly(syncArchive),
    restore: localOnly(syncRestore),
    remove: localOnly(syncRemove),
    hydrate,
    refresh,
    refreshOne,
    remember,
    createAsync: (draft, options) => {
      if (!remote) return Promise.resolve(syncCreate(draft))
      if (serverAssignsIds) {
        const startEpoch = epoch
        return remote.create(draft, undefined, options).then((created) => {
          if (startEpoch === epoch) upsert(created)
          return created
        })
      }
      // Serialize creates per store so concurrent callers (e.g. Promise.all) never compute duplicate nextId values.
      const startEpoch = epoch
      const run = createQueue.catch(() => undefined).then(async () => {
        await refresh()
        if (startEpoch !== epoch) throw new UserFacingError('Data was reset before this save completed.')
        const taken = new Set([...records.map((r) => r.id), ...retired])
        const id = nextId(taken)
        if (taken.has(id)) throw new Error(`${id} is already in use`)
        try {
          const created = await remote.create(draft, id, options)
          if (startEpoch === epoch) upsert(created)
          return created
        } catch (err) {
          if (err instanceof ConflictError && startEpoch === epoch) {
            await refresh().catch(() => undefined)
          }
          throw err
        }
      })
      createQueue = run.then(() => undefined, () => undefined)
      return run
    },
    updateAsync: async (id, version, changes, options) => {
      if (!remote) return syncUpdate(id, version, changes)
      const startEpoch = epoch
      try {
        const updated = await remote.update(id, version, changes, options)
        if (startEpoch === epoch) upsert(updated)
        return updated
      } catch (err) {
        return await reconcileConflict(id, err, startEpoch)
      }
    },
    archiveAsync: async (id, version, reason, options) => {
      if (!remote) return syncArchive(id, version, reason)
      const archiveReason = reason.trim()
      if (!archiveReason) throw new UserFacingError('Give a reason for archiving this record.')
      const startEpoch = epoch
      try {
        const archived = await remote.archive(id, version, archiveReason, options)
        if (startEpoch === epoch) upsert(archived)
        return archived
      } catch (err) {
        return await reconcileConflict(id, err, startEpoch)
      }
    },
    restoreAsync: async (id, version, options) => {
      if (!remote) return syncRestore(id, version)
      const startEpoch = epoch
      try {
        const restored = await remote.restore(id, version, options)
        if (startEpoch === epoch) upsert(restored)
        return restored
      } catch (err) {
        return await reconcileConflict(id, err, startEpoch)
      }
    },
    removeAsync: async (id, version, options) => {
      if (!remote) {
        syncRemove(id, version)
        return
      }
      const startEpoch = epoch
      try {
        await remote.remove(id, version, options)
        if (startEpoch === epoch) {
          retired = [...retired, id]
          save(records.filter((r) => r.id !== id))
        }
      } catch (err) {
        await reconcileConflict(id, err, startEpoch)
      }
    },
    subscribe: (listener) => {
      if (!remote && listeners.size === 0 && typeof window !== 'undefined') {
        window.addEventListener('storage', handleStorageEvent)
      }
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
        if (!remote && listeners.size === 0 && typeof window !== 'undefined') {
          window.removeEventListener('storage', handleStorageEvent)
        }
      }
    },
  }

  if (apiStore === undefined) {
    hydrators.set(key, hydrate)
    // Every row of a partial list counts as a read of a personal record; its own pages load what they show
    if (!(serverListIsPartial && ownServerStore)) refreshers.set(key, refresh)
  }

  return store
}

async function runAll(map: Map<string, () => Promise<readonly StoredRecord[]>>): Promise<HydrationResult> {
  if (!isApiMode) return { ok: true, failedKeys: [], message: null }
  const entries = [...map.entries()]
  const settled = await Promise.allSettled(entries.map(([, run]) => run()))
  const failedKeys: string[] = []
  let firstError: string | null = null
  settled.forEach((result, idx) => {
    if (result.status === 'rejected') {
      failedKeys.push(entries[idx][0])
      if (!firstError) {
        firstError = result.reason instanceof Error ? result.reason.message : 'Failed to load data from API.'
      }
    }
  })
  return {
    ok: failedKeys.length === 0,
    failedKeys,
    message: failedKeys.length
      ? `${firstError ?? 'Could not load all collections from the API.'} (${failedKeys.join(', ')})`
      : null,
  }
}

export function hydrateAllStores(): Promise<HydrationResult> {
  return runAll(hydrators)
}

export function refreshAllStores(): Promise<HydrationResult> {
  return runAll(refreshers)
}

export function resetMockData() {
  if (isApiMode) throw new UserFacingError('Demo data can only be reset in local mock mode.')
  assertAllowed(signedInUser, 'settings.reset')
  for (const reset of resets.values()) reset()
  try {
    for (const key of extraStorageKeys) localStorage.removeItem(key)
  } catch {
    // Ignore storage access errors in private or restricted environments.
  }
}
