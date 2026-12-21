import { UserFacingError } from './errors'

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

function isEditStamp(value: unknown): value is EditStamp {
  if (typeof value !== 'object' || value === null) return false
  const stamp = value as Record<string, unknown>
  return (
    typeof stamp.by === 'string' &&
    typeof stamp.at === 'string' &&
    typeof stamp.version === 'number' &&
    Number.isInteger(stamp.version) &&
    stamp.version >= 1
  )
}

export function isStoredRecord(value: unknown): value is StoredRecord {
  if (typeof value !== 'object' || value === null) return false
  const candidate = value as Record<string, unknown>
  return (
    typeof candidate.id === 'string' &&
    candidate.id.trim().length > 0 &&
    typeof candidate.version === 'number' &&
    Number.isInteger(candidate.version) &&
    candidate.version >= 1 &&
    'archivedAt' in candidate &&
    (candidate.archivedAt === null || (typeof candidate.archivedAt === 'string' && candidate.archivedAt.trim().length > 0)) &&
    (candidate.archiveReason === undefined || typeof candidate.archiveReason === 'string') &&
    (candidate.edited === undefined || isEditStamp(candidate.edited))
  )
}

export class ConflictError<T extends StoredRecord = StoredRecord> extends Error {
  readonly current: T | null

  constructor(current: T | null) {
    super(current ? `${current.id} was changed by someone else` : 'This record no longer exists')
    this.name = 'ConflictError'
    this.current = current
  }
}

export class NotFoundError extends UserFacingError {
  constructor(message = 'The requested record was not found.') {
    super(message)
    this.name = 'NotFoundError'
  }
}
