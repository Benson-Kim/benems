import { serverRequest, type AsyncStore } from './apiClient'
import { formatDate } from './dates'
import { OutdatedRecordError, UserFacingError } from './errors'
import { queryClient } from './queryClient'
import { registerSessionTeardown } from './sessionTeardown'
import { ConflictError, type StoredRecord } from './storeTypes'

/** What every client of the server's record endpoints shares: paging and small conversions. */

export type QueryValue = string | number | boolean | null | undefined

export interface CursorPage<T> {
  items: T[]
  next_cursor: string | null
}

/** The most rows the server returns in one page. */
export const PAGE_LIMIT = 100
const MAX_PAGES = 20

/** `path` with the given filters; null, undefined and blank values are left out. */
export function withQuery(path: string, filters: Readonly<Record<string, QueryValue>>): string {
  const search = new URLSearchParams()
  for (const [name, value] of Object.entries(filters)) {
    if (value !== null && value !== undefined && value !== '') search.set(name, String(value))
  }
  const query = search.toString()
  return query ? `${path}?${query}` : path
}

export async function getPage<T>(path: string, filters: Readonly<Record<string, QueryValue>> = {}, signal?: AbortSignal): Promise<CursorPage<T>> {
  const page = await serverRequest<CursorPage<T>>(withQuery(path, filters), { signal })
  if (!Array.isArray(page.items)) throw new UserFacingError('The server returned a list this app cannot read.')
  return page
}

/** Every row of a list that belongs to one record. Never use it for a whole collection. */
export async function getAll<T>(path: string, filters: Readonly<Record<string, QueryValue>> = {}, signal?: AbortSignal): Promise<T[]> {
  const rows: T[] = []
  let cursor: string | null = null
  for (let page = 0; page < MAX_PAGES; page += 1) {
    const next: CursorPage<T> = await getPage<T>(path, { ...filters, limit: PAGE_LIMIT, cursor }, signal)
    rows.push(...next.items)
    if (!next.next_cursor) return rows
    cursor = next.next_cursor
  }
  throw new UserFacingError('This list is too long to show here.')
}

let started = 0
const shown = new Map<string, number>()

/**
 * Call when a load of `key` starts, and again through the returned function when it has its rows.
 * False means a load that started later is already on the screen, so these rows must be dropped.
 */
export function beginLoad(key: string): () => boolean {
  started += 1
  const mine = started
  return () => {
    if (mine < (shown.get(key) ?? 0)) return false
    shown.set(key, mine)
    return true
  }
}

registerSessionTeardown('record-loads', () => shown.clear())

/** Runs a change, then reloads. A stale version reloads too and says so in words the screens can show. */
export async function explainStale<T>(change: () => Promise<T>, reload: () => Promise<void>): Promise<T> {
  let result: T
  try {
    result = await change()
  } catch (err) {
    const outdated = err instanceof OutdatedRecordError
    if (!outdated && !(err instanceof ConflictError)) throw err
    await reload().catch(() => undefined)
    if (outdated) throw err
    throw new UserFacingError('Someone else changed this record, so nothing was saved. Open it again to see the latest version.')
  }
  // The change is saved, so a failed reload must not read as a failed save. The screens read again and say what is old
  await reload().catch(() => queryClient.invalidateQueries({ queryKey: ['beneficiary-records'] }))
  return result
}

export const seg = (segment: string): string => {
  const trimmed = segment.trim()
  if (!trimmed) throw new UserFacingError('A record identifier is required.')
  return encodeURIComponent(trimmed)
}

export function localDay(timestamp: string): string {
  const at = new Date(timestamp)
  if (Number.isNaN(at.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`
}

export const localTime = (timestamp: string): string => {
  const at = new Date(timestamp)
  return Number.isNaN(at.getTime()) ? '' : at.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
}

export const displayDay = (iso: string | null): string => (iso ? formatDate(iso) : '')

/** Undefined for the empty text the server stores in a field nobody filled in. */
export const filled = (value: string | null): string | undefined => (value?.trim() ? value : undefined)

export const initialsOf = (name: string): string =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join('')

/** For a record the server returns one owner at a time: its own module loads it, never the sign-in load. */
export function loadedOnDemand<T extends StoredRecord>(): AsyncStore<T> {
  const refuse = () => Promise.reject(new UserFacingError('This change must be saved through the server. Reload the page and try again.'))
  return {
    list: () => Promise.resolve([]),
    get: () => Promise.resolve(null),
    create: refuse,
    update: refuse,
    archive: refuse,
    restore: refuse,
    remove: refuse,
  }
}
