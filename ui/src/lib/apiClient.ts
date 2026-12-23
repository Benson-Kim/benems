import { UserFacingError } from './errors'
import { signedInUser, signOutSession } from './session'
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

export const hasCsrfToken = () => csrfToken() !== null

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

/** Upper bound for one API call, headers and body included; a hung server must not hang the UI. */
export const REQUEST_TIMEOUT_MS = 30_000

/** Runs `work` under a deadline, keeping the caller's own abort signal working. */
async function withDeadline<T>(
  callerSignal: AbortSignal | null | undefined,
  timeoutMs: number,
  work: (signal: AbortSignal) => Promise<T>,
): Promise<T> {
  const controller = new AbortController()
  let timedOut = false
  const timer = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutMs)
  const forwardAbort = () => controller.abort()
  if (callerSignal?.aborted) controller.abort()
  else callerSignal?.addEventListener('abort', forwardAbort, { once: true })
  try {
    return await work(controller.signal)
  } catch (err) {
    if (timedOut && !callerSignal?.aborted) {
      throw new UserFacingError('The server took too long to respond. Try again.', { retryable: true })
    }
    throw err
  } finally {
    clearTimeout(timer)
    callerSignal?.removeEventListener('abort', forwardAbort)
  }
}

/** Sends one same-origin request with cookies and, on unsafe methods, the CSRF header. */
async function transmit(baseUrl: string, path: string, init: RequestInit, method: string): Promise<Response> {
  const headers = new Headers(init.headers)

  if (init.body !== undefined && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  // Local json-server reads the acting member from this header; the real API ignores it
  if (import.meta.env.DEV && signedInUser.memberId) {
    headers.set('X-Actor-Id', signedInUser.memberId)
  }

  if (UNSAFE_METHODS.has(method)) {
    const token = csrfToken()
    if (token && !headers.has('X-CSRFToken')) {
      headers.set('X-CSRFToken', token)
    }
  }

  try {
    return await fetch(`${baseUrl}${path}`, {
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
}

async function toResult<T>(response: Response, method: string): Promise<T> {
  if (response.status === 401) {
    // The server no longer knows this session: drop the local one too, so pages stop showing its data
    signOutSession()
    throw new UserFacingError('Your session has expired. Sign in again to continue.')
  }
  if (response.status === 403) {
    const body = (await parseJsonSafe(response)) as ApiErrorBody | null
    throw new UserFacingError(extractErrorMessage(body) ?? 'You do not have permission to perform this action.')
  }
  if (response.status === 404) {
    throw new NotFoundError()
  }
  if (response.status === 409 || response.status === 412) {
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

async function request<T>(baseUrl: string, path: string, init: RequestInit = {}, timeoutMs = REQUEST_TIMEOUT_MS): Promise<T> {
  const method = (init.method ?? 'GET').toUpperCase()
  return withDeadline(init.signal, timeoutMs, async (signal) =>
    toResult<T>(await transmit(baseUrl, path, { ...init, signal }, method), method),
  )
}

export interface RawApiResponse {
  status: number
  /** Parsed JSON body, or null when the body is empty or not JSON. */
  body: unknown
}

/**
 * Same transport as the record stores (same-origin cookies, CSRF header, deadline, network errors)
 * but every HTTP status is returned to the caller: auth flows answer 401 with an MFA challenge.
 */
export async function apiFetch(baseUrl: string, path: string, init: RequestInit = {}, timeoutMs = REQUEST_TIMEOUT_MS): Promise<RawApiResponse> {
  const method = (init.method ?? 'GET').toUpperCase()
  return withDeadline(init.signal, timeoutMs, async (signal) => {
    const response = await transmit(baseUrl, path, { ...init, signal }, method)
    return { status: response.status, body: response.status === 204 ? null : await parseJsonSafe(response) }
  })
}

export const apiErrorMessage = (body: unknown): string | null =>
  typeof body === 'object' && body !== null ? extractErrorMessage(body as ApiErrorBody) : null

/** Per-call options for mutating requests. */
export interface MutationOptions {
  /** Reuse the same key when retrying one logical change, so the server applies it only once. */
  idempotencyKey?: string
}

export interface AsyncStore<T extends StoredRecord> {
  list(params?: Record<string, string | number | boolean | undefined>, signal?: AbortSignal): Promise<T[]>
  get(id: string, signal?: AbortSignal): Promise<T | null>
  /** `id` is used by json-server only; in api mode the server assigns the identifier. */
  create(draft: Draft<T>, id: string, options?: MutationOptions): Promise<T>
  update(id: string, version: number, changes: Partial<Draft<T>>, options?: MutationOptions): Promise<T>
  archive(id: string, version: number, reason: string, options?: MutationOptions): Promise<T>
  restore(id: string, version: number, options?: MutationOptions): Promise<T>
  remove(id: string, version: number, options?: MutationOptions): Promise<void>
}

/**
 * api: the server owns ids, versions and edit stamps; writes go straight out with If-Match.
 * json-server: local development only; the client reads, stamps and PUTs whole records.
 */
export type ApiStoreMode = 'api' | 'json-server'

export interface ApiStoreOptions {
  mode?: ApiStoreMode
}

/** api when the base URL points at an /api/ path, json-server otherwise. */
export const defaultApiStoreMode = (baseUrl: string): ApiStoreMode =>
  /\/api(?:\/|$)/.test(baseUrl) ? 'api' : 'json-server'

const idempotencyKeyFor = (options?: MutationOptions): string => {
  const given = options?.idempotencyKey?.trim()
  return given ? given : newIdempotencyKey()
}

/** Fields only the server may set; never sent from the client in api mode. */
const SERVER_OWNED_FIELDS = ['id', 'version', 'edited', 'archivedAt', 'archiveReason'] as const

function withoutServerFields(values: object): Record<string, unknown> {
  const body: Record<string, unknown> = { ...(values as Record<string, unknown>) }
  for (const field of SERVER_OWNED_FIELDS) delete body[field]
  return body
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

function assertStoredRecord<T extends StoredRecord>(value: unknown): T {
  if (!isStoredRecord(value)) {
    throw new UserFacingError('The API returned an invalid record payload.')
  }
  return value as T
}

/**
 * Creates an async REST store for an /api/v1 resource (or a local json-server collection)
 * with same-origin credentials, CSRF headers, If-Match version headers, and idempotency keys.
 */
export function createApiStore<T extends StoredRecord>(
  resource: string,
  baseUrl = apiBaseUrl,
  options: ApiStoreOptions = {},
): AsyncStore<T> {
  if (typeof baseUrl !== 'string' || !baseUrl.trim()) {
    throw new UserFacingError('The API address is not configured.')
  }
  const root = baseUrl.trim().replace(/\/+$/, '')
  const mode = options.mode ?? defaultApiStoreMode(root)
  const normalizedResource = resource.replace(/^\/+|\/+$/g, '')
  if (!normalizedResource) throw new UserFacingError('A resource name is required.')
  const collection = `/${normalizedResource}`
  const item = (id: string) => {
    const trimmed = id.trim()
    if (!trimmed) throw new UserFacingError('A record identifier is required.')
    return `${collection}/${encodeURIComponent(trimmed)}`
  }

  /** json-server only: it has no If-Match support, so the version is checked with a read first. */
  const getCurrent = async (id: string, version: number): Promise<T> => {
    const current = await request<T | null>(root, item(id)).catch((err) => {
      if (err instanceof NotFoundError) return null
      throw err
    })
    if (!current || current.version !== version) throw new ConflictError(current)
    return current
  }

  const list: AsyncStore<T>['list'] = async (params, signal) => {
    const rows = await request<unknown>(root, `${collection}${queryString(params)}`, signal ? { signal } : {})
    if (!Array.isArray(rows) || !rows.every(isStoredRecord)) {
      throw new UserFacingError('The API returned an unexpected list response.')
    }
    return rows as T[]
  }

  const get: AsyncStore<T>['get'] = async (id, signal) => {
    try {
      const raw = await request<unknown>(root, item(id), signal ? { signal } : {})
      return assertStoredRecord<T>(raw)
    } catch (err) {
      if (err instanceof NotFoundError) return null
      throw err
    }
  }

  if (mode === 'api') {
    const write = async (path: string, method: 'POST' | 'PATCH' | 'DELETE', version: number | null, body: unknown, opts?: MutationOptions) => {
      const headers: Record<string, string> = { 'Idempotency-Key': idempotencyKeyFor(opts) }
      if (version !== null) headers['If-Match'] = `W/"${version}"`
      return request<unknown>(root, path, {
        method,
        headers,
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      })
    }
    return {
      list,
      get,
      create: async (draft, _id, opts) => assertStoredRecord<T>(await write(collection, 'POST', null, withoutServerFields(draft), opts)),
      update: async (id, version, changes, opts) =>
        assertStoredRecord<T>(await write(item(id), 'PATCH', version, withoutServerFields(changes), opts)),
      archive: async (id, version, reason, opts) => {
        const archiveReason = reason.trim()
        if (!archiveReason) throw new UserFacingError('Give a reason for archiving this record.')
        return assertStoredRecord<T>(await write(`${item(id)}/archive`, 'POST', version, { reason: archiveReason }, opts))
      },
      restore: async (id, version, opts) => assertStoredRecord<T>(await write(`${item(id)}/restore`, 'POST', version, {}, opts)),
      remove: async (id, version, opts) => {
        await write(item(id), 'DELETE', version, undefined, opts)
      },
    }
  }

  return {
    list,
    get,

    create: async (draft, id, opts) => {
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
      const raw = await request<unknown>(root, collection, {
        method: 'POST',
        headers: { 'Idempotency-Key': idempotencyKeyFor(opts) },
        body: JSON.stringify(record),
      })
      return assertStoredRecord<T>(raw)
    },

    update: async (id, version, changes, opts) => {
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
      const raw = await request<unknown>(root, item(id), {
        method: 'PUT',
        headers: {
          'If-Match': `W/"${version}"`,
          'Idempotency-Key': idempotencyKeyFor(opts),
        },
        body: JSON.stringify(saved),
      })
      return assertStoredRecord<T>(raw)
    },

    archive: async (id, version, reason, opts) => {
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
      const raw = await request<unknown>(root, item(id), {
        method: 'PUT',
        headers: {
          'If-Match': `W/"${version}"`,
          'Idempotency-Key': idempotencyKeyFor(opts),
        },
        body: JSON.stringify(saved),
      })
      return assertStoredRecord<T>(raw)
    },

    restore: async (id, version, opts) => {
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
      const raw = await request<unknown>(root, item(id), {
        method: 'PUT',
        headers: {
          'If-Match': `W/"${version}"`,
          'Idempotency-Key': idempotencyKeyFor(opts),
        },
        body: JSON.stringify(saved),
      })
      return assertStoredRecord<T>(raw)
    },

    remove: async (id, version, opts) => {
      const record = await getCurrent(id, version)
      if (!record.archivedAt) throw new UserFacingError('Archive this record before deleting it.')
      await request<void>(root, item(id), {
        method: 'DELETE',
        headers: {
          'If-Match': `W/"${version}"`,
          'Idempotency-Key': idempotencyKeyFor(opts),
        },
      })
    },
  }
}
