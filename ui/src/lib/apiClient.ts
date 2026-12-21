import { UserFacingError } from './errors'
import { signedInUser } from './session'
import { ConflictError, NotFoundError, isStoredRecord, type Draft, type EditStamp, type StoredRecord } from './storeTypes'

const rawBaseUrl = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim()

/** True only when VITE_API_BASE_URL is explicitly configured; default stays in localStorage mock mode. */
export const isApiMode = Boolean(rawBaseUrl)

export const apiBaseUrl = rawBaseUrl ? rawBaseUrl.replace(/\/+$/, '') : ''

const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

export interface ApiErrorBody {
  code?: string
  message?: unknown
  detail?: unknown
  current?: unknown
}

function extractErrorMessage(body: ApiErrorBody | null): string | null {
  if (!body || typeof body !== 'object') return null
  if (typeof body.message === 'string' && body.message.trim()) return body.message.trim()
  if (typeof body.detail === 'string' && body.detail.trim()) return body.detail.trim()
  return null
}

function readCookie(name: string): string | null {
  if (typeof document === 'undefined' || !document.cookie) return null
  const prefix = `${name}=`
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim()
    if (trimmed.startsWith(prefix)) {
      const raw = trimmed.slice(prefix.length)
      try {
        return decodeURIComponent(raw)
      } catch {
        return raw
      }
    }
  }
  return null
}

function csrfToken(): string | null {
  return readCookie('__Host-kh_csrftoken') ?? readCookie('csrftoken')
}

function newIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `idem-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

async function parseJsonSafe(response: Response): Promise<unknown> {
  const text = await response.text().catch(() => '')
  if (!text.trim()) return null
  try {
    return JSON.parse(text) as unknown
  } catch {
    return null
  }
}

function extractConflictRecord(payload: unknown): StoredRecord | null {
  if (isStoredRecord(payload)) return payload
  if (typeof payload === 'object' && payload !== null && 'current' in payload) {
    const wrapped = (payload as ApiErrorBody).current
    if (isStoredRecord(wrapped)) return wrapped
  }
  return null
}

async function request<T>(baseUrl: string, path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const method = (init.method ?? 'GET').toUpperCase()

  if (init.body !== undefined && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  // Only send mock actor header in local development (json-server); Django ignores/bans it.
  if (import.meta.env.DEV) {
    headers.set('X-Actor-Id', signedInUser.memberId)
  }

  if (UNSAFE_METHODS.has(method)) {
    const token = csrfToken()
    if (token && !headers.has('X-CSRFToken')) {
      headers.set('X-CSRFToken', token)
    }
  }

  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, {
      ...init,
      method,
      headers,
      credentials: 'same-origin',
    })
  } catch (err) {
    if ((err instanceof DOMException && err.name === 'AbortError') || init.signal?.aborted) {
      throw err
    }
    throw new UserFacingError(
      import.meta.env.DEV
        ? `Could not reach API at ${baseUrl}. Make sure the API server is running.`
        : 'Could not reach the server. Check your connection and try again.',
      { retryable: true },
    )
  }

  if (response.status === 401) {
    throw new UserFacingError('Your session has expired. Sign in again to continue.')
  }
  if (response.status === 403) {
    const body = (await parseJsonSafe(response)) as ApiErrorBody | null
    throw new UserFacingError(extractErrorMessage(body) ?? 'You do not have permission to perform this action.')
  }
  if (response.status === 404) {
    throw new NotFoundError()
  }
  if (response.status === 409) {
    const payload = await parseJsonSafe(response)
    throw new ConflictError(extractConflictRecord(payload))
  }
  if (!response.ok) {
    const body = (await parseJsonSafe(response)) as ApiErrorBody | null
    const retryable = response.status >= 500 || response.status === 429 || response.status === 408
    throw new UserFacingError(extractErrorMessage(body) ?? `Request failed (${response.status}).`, { retryable })
  }
  if (response.status === 204) return undefined as T
  const parsed = await parseJsonSafe(response)
  if (parsed === null) {
    if (method === 'DELETE') return undefined as T
    throw new UserFacingError('The API returned an unexpected response.')
  }
  return parsed as T
}

export interface AsyncStore<T extends StoredRecord> {
  list(params?: Record<string, string | number | boolean | undefined>, signal?: AbortSignal): Promise<T[]>
  get(id: string, signal?: AbortSignal): Promise<T | null>
  create(draft: Draft<T>, id: string): Promise<T>
  update(id: string, version: number, changes: Partial<Draft<T>>): Promise<T>
  archive(id: string, version: number, reason: string): Promise<T>
  restore(id: string, version: number): Promise<T>
  remove(id: string, version: number): Promise<void>
}

function queryString(params?: Record<string, string | number | boolean | undefined>): string {
  if (!params) return ''
  const search = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined) search.set(k, String(v))
  }
  const str = search.toString()
  return str ? `?${str}` : ''
}

function stampFor(version: number): EditStamp {
  return { by: signedInUser.name, at: new Date().toISOString(), version }
}

/**
 * Creates an async REST store targeting a json-server collection (or future Django /api/v1 resource)
 * with same-origin credentials, CSRF headers, If-Match version headers, and idempotency keys.
 */
function assertStoredRecord<T extends StoredRecord>(value: unknown): T {
  if (!isStoredRecord(value)) {
    throw new UserFacingError('The API returned an invalid record payload.')
  }
  return value as T
}

export function createApiStore<T extends StoredRecord>(resource: string, baseUrl = apiBaseUrl): AsyncStore<T> {
  const normalizedResource = resource.replace(/^\/+|\/+$/g, '')
  if (!normalizedResource) throw new UserFacingError('A resource name is required.')
  const collection = `/${normalizedResource}`
  const item = (id: string) => {
    const trimmed = id.trim()
    if (!trimmed) throw new UserFacingError('A record identifier is required.')
    return `${collection}/${encodeURIComponent(trimmed)}`
  }

  const getCurrent = async (id: string, version: number): Promise<T> => {
    const current = await request<T | null>(baseUrl, item(id)).catch((err) => {
      if (err instanceof NotFoundError) return null
      throw err
    })
    if (!current || current.version !== version) throw new ConflictError(current)
    return current
  }

  return {
    list: async (params, signal) => {
      const rows = await request<unknown>(baseUrl, `${collection}${queryString(params)}`, signal ? { signal } : {})
      if (!Array.isArray(rows) || !rows.every(isStoredRecord)) {
        throw new UserFacingError('The API returned an unexpected list response.')
      }
      return rows as T[]
    },

    get: async (id, signal) => {
      try {
        const raw = await request<unknown>(baseUrl, item(id), signal ? { signal } : {})
        return assertStoredRecord<T>(raw)
      } catch (err) {
        if (err instanceof NotFoundError) return null
        throw err
      }
    },

    create: async (draft, id) => {
      const trimmedId = id.trim()
      if (!trimmedId) throw new UserFacingError('A record identifier is required.')
      const record = {
        ...draft,
        id: trimmedId,
        version: 1,
        archivedAt: null,
        archiveReason: undefined,
        edited: stampFor(1),
      } as T
      const raw = await request<unknown>(baseUrl, collection, {
        method: 'POST',
        headers: { 'Idempotency-Key': newIdempotencyKey() },
        body: JSON.stringify(record),
      })
      return assertStoredRecord<T>(raw)
    },

    update: async (id, version, changes) => {
      const record = await getCurrent(id, version)
      const nextVersion = record.version + 1
      const saved: T = {
        ...record,
        ...changes,
        id: record.id,
        version: nextVersion,
        archivedAt: record.archivedAt,
        archiveReason: record.archiveReason,
        edited: stampFor(nextVersion),
      }
      const raw = await request<unknown>(baseUrl, item(id), {
        method: 'PUT',
        headers: {
          'If-Match': `W/"${version}"`,
          'Idempotency-Key': newIdempotencyKey(),
        },
        body: JSON.stringify(saved),
      })
      return assertStoredRecord<T>(raw)
    },

    archive: async (id, version, reason) => {
      const record = await getCurrent(id, version)
      if (record.archivedAt) throw new UserFacingError('This record is already archived.')
      const archiveReason = reason.trim()
      if (!archiveReason) throw new UserFacingError('Give a reason for archiving this record.')
      const nextVersion = record.version + 1
      const saved: T = {
        ...record,
        archivedAt: new Date().toISOString(),
        archiveReason,
        version: nextVersion,
        edited: stampFor(nextVersion),
      }
      const raw = await request<unknown>(baseUrl, item(id), {
        method: 'PUT',
        headers: {
          'If-Match': `W/"${version}"`,
          'Idempotency-Key': newIdempotencyKey(),
        },
        body: JSON.stringify(saved),
      })
      return assertStoredRecord<T>(raw)
    },

    restore: async (id, version) => {
      const record = await getCurrent(id, version)
      if (!record.archivedAt) throw new UserFacingError('This record is not archived.')
      const nextVersion = record.version + 1
      const saved: T = {
        ...record,
        archivedAt: null,
        archiveReason: undefined,
        version: nextVersion,
        edited: stampFor(nextVersion),
      }
      const raw = await request<unknown>(baseUrl, item(id), {
        method: 'PUT',
        headers: {
          'If-Match': `W/"${version}"`,
          'Idempotency-Key': newIdempotencyKey(),
        },
        body: JSON.stringify(saved),
      })
      return assertStoredRecord<T>(raw)
    },

    remove: async (id, version) => {
      const record = await getCurrent(id, version)
      if (!record.archivedAt) throw new UserFacingError('Archive this record before deleting it.')
      await request<void>(baseUrl, item(id), {
        method: 'DELETE',
        headers: {
          'If-Match': `W/"${version}"`,
          'Idempotency-Key': newIdempotencyKey(),
        },
      })
    },
  }
}
