import { UserFacingError } from './errors'
import { signedInUser } from './session'

export interface EditStamp {
  by: string
  at: string
  version: number
}

export interface StoredRecord {
  id: string
  version: number
  archivedAt: string | null
  archiveReason?: string
  edited?: EditStamp
}

export type Draft<T extends StoredRecord> = Omit<T, keyof StoredRecord>

export class ConflictError<T extends StoredRecord> extends Error {
  readonly current: T | null

  constructor(current: T | null) {
    super(current ? `${current.id} was changed by someone else` : 'This record no longer exists')
    this.name = 'ConflictError'
    this.current = current
  }
}

export interface MockStore<T extends StoredRecord> {
  list(): readonly T[]
  get(id: string): T | null
  create(draft: Draft<T>): T
  update(id: string, version: number, changes: Partial<Draft<T>>): T
  archive(id: string, version: number, reason: string): T
  restore(id: string, version: number): T
  remove(id: string, version: number): void
}

interface StoreOptions<T extends StoredRecord> {
  key: string
  revision: number
  seed: readonly T[]
  nextId: (taken: ReadonlySet<string>) => string
  now?: () => string
  editor?: () => string
}

interface Stored<T> {
  revision: number
  records: T[]
  retired?: string[]
}

const storagePrefix = 'benems.mock.'
const resets = new Map<string, () => void>()

function readStored<T>(key: string, revision: number): Stored<T> | null {
  try {
    const raw = localStorage.getItem(storagePrefix + key)
    const stored = raw ? (JSON.parse(raw) as Stored<T>) : null
    return stored?.revision === revision ? stored : null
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

export function createMockStore<T extends StoredRecord>({
  key,
  revision,
  seed,
  nextId,
  now = () => new Date().toISOString(),
  editor = () => signedInUser.name,
}: StoreOptions<T>): MockStore<T> {
  const stored = readStored<T>(key, revision)
  let records: T[] = stored?.records ?? [...seed]
  let retired: string[] = stored?.retired ?? []
  resets.set(key, () => {
    records = [...seed]
    retired = []
    writeStored(key, null)
  })

  const save = (next: T[]) => {
    records = next
    writeStored(key, { revision, records: next, retired })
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

  return {
    list: () => records,
    get: find,
    create: (draft) => {
      const taken = new Set([...records.map((r) => r.id), ...retired])
      const id = nextId(taken)
      if (taken.has(id)) throw new Error(`${id} is already in use`)
      const record = { ...draft, id, version: 1, archivedAt: null, edited: stampFor(1) } as T
      save([...records, record])
      return record
    },
    update: (id, version, changes) => {
      const record = current(id, version)
      return replace(record, { ...record, ...changes, archivedAt: record.archivedAt })
    },
    archive: (id, version, reason) => {
      const record = current(id, version)
      if (record.archivedAt) throw new Error(`${id} is already archived`)
      const archiveReason = reason.trim()
      if (!archiveReason) throw new UserFacingError('Give a reason for archiving this record.')
      return replace(record, { ...record, archivedAt: now(), archiveReason })
    },
    restore: (id, version) => {
      const record = current(id, version)
      if (!record.archivedAt) throw new Error(`${id} is not archived`)
      return replace(record, { ...record, archivedAt: null, archiveReason: undefined })
    },
    remove: (id, version) => {
      const record = current(id, version)
      if (!record.archivedAt) throw new Error(`${id} must be archived before it is deleted`)
      retired = [...retired, id]
      save(records.filter((r) => r.id !== id))
    },
  }
}

export function resetMockData() {
  for (const reset of resets.values()) reset()
}
