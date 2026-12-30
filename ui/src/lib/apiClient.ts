import { apiBaseUrl, apiMode, isApiMode, isServerApiMode } from './apiMode'
import { AccessBudgetExceededError, MfaEnrollmentRequiredError, OutdatedRecordError, SlowDownError, StepUpRequiredError, UserFacingError } from './errors'
import { confirmForAccessBudget } from './budgetStepUp'
import { compartmentSignal } from './compartment'
import { newIdempotencyKey } from './idempotency'
import { signedInUser, signOutSession } from './session'
import { ConflictError, NotFoundError, isStoredRecord, type Draft, type EditStamp, type StoredRecord } from './storeTypes'

export { apiBaseUrl, apiMode, isApiMode, isServerApiMode }

const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

/** The server's error envelope is `{ status, error: { code, message, details? }, request_id? }`. */
export interface ApiErrorBody {
  code?: unknown
  message?: unknown
  detail?: unknown
  current?: unknown
  error?: { code?: unknown; message?: unknown; details?: unknown }
}

const nonBlank = (value: unknown): string | null => (typeof value === 'string' && value.trim() ? value.trim() : null)

function extractErrorMessage(body: ApiErrorBody | null): string | null {
  if (!body || typeof body !== 'object') return null
  const nested = body.error && typeof body.error === 'object' ? body.error : null
  return nonBlank(nested?.message) ?? nonBlank(body.message) ?? nonBlank(body.detail)
}

/** Machine-readable reason, such as `step_up_required` or `mfa_enrollment_required`. */
export function apiErrorCode(body: unknown): string | null {
  if (!body || typeof body !== 'object') return null
  const b = body as ApiErrorBody
  const nested = b.error && typeof b.error === 'object' ? b.error : null
  return nonBlank(nested?.code) ?? nonBlank(b.code)
}

/**
 * The refusal for too many sensitive records opened in a short time. It shares status 428 with a
 * missing If-Match, so only the code identifies it.
 */
export function accessBudgetError(body: unknown): AccessBudgetExceededError | null {
  if (apiErrorCode(body) !== 'access_budget_exceeded') return null
  const nested = (body as ApiErrorBody).error
  const details = nested && typeof nested === 'object' && nested.details && typeof nested.details === 'object' ? (nested.details as Record<string, unknown>) : {}
  const window = details.window === 'hour' || details.window === 'day' ? details.window : null
  const limit = typeof details.limit === 'number' && Number.isInteger(details.limit) && details.limit > 0 ? details.limit : null
  return new AccessBudgetExceededError(window, limit)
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

const CSRF_TOKEN_SHAPE = /^[A-Za-z0-9_-]{32,128}$/

/**
 * Over HTTPS, and always outside development, only the __Host- cookie counts: a sibling subdomain
 * can plant a plain `csrftoken` cookie, but never a __Host- one.
 */
function csrfToken(): string | null {
  const secureContext =
    !import.meta.env.DEV || (typeof window !== 'undefined' && window.location?.protocol === 'https:')
  const token = readCookie('__Host-kh_csrftoken') ?? (secureContext ? null : readCookie('csrftoken'))
  return token !== null && CSRF_TOKEN_SHAPE.test(token) ? token : null
}

export const hasCsrfToken = () => csrfToken() !== null

/** GET that makes the server set the CSRF cookie; relative to the API base URL. */
export const CSRF_BOOTSTRAP_PATH =
  ((import.meta.env.VITE_CSRF_BOOTSTRAP_PATH as string | undefined)?.trim() || '/config').replace(/^(?!\/)/, '/')

const csrfBootstraps = new Map<string, Promise<void>>()

/** Concurrent unsafe calls on a cold page share one bootstrap request. */
async function ensureCsrfToken(baseUrl: string): Promise<string> {
  const existing = csrfToken()
  if (existing) return existing
  let pending = csrfBootstraps.get(baseUrl)
  if (!pending) {
    pending = withDeadline(null, REQUEST_TIMEOUT_MS, async (signal) => {
      await fetch(`${baseUrl}${CSRF_BOOTSTRAP_PATH}`, { method: 'GET', credentials: 'same-origin', signal })
    })
      .catch(() => undefined)
      .finally(() => csrfBootstraps.delete(baseUrl))
    csrfBootstraps.set(baseUrl, pending)
  }
  await pending
  const token = csrfToken()
  if (!token) throw new UserFacingError('A secure session could not be started. Reload the page and try again.', { retryable: true })
  return token
}

type UnauthorizedHandler = () => void
let unauthorizedHandler: UnauthorizedHandler = () => signOutSession()

/** Runs when the server answers 401 to a record request: the session it knew has ended. */
export function registerUnauthorizedHandler(handler: UnauthorizedHandler): void {
  unauthorizedHandler = handler
}

let accessEndedHandler: () => void = () => undefined

/** Runs when the server says that the grant in use has ended. The person may hold others, so the session goes on. */
export function registerAccessEndedHandler(handler: () => void): void {
  accessEndedHandler = handler
}

/** Call with every refusal, whichever way its caller reads it. */
function noticeEndedAccess(status: number, body: unknown): void {
  if (status === 403 && apiErrorCode(body) === 'compartment_grant_inactive') accessEndedHandler()
}

let mfaEnrollmentHandler: (() => void) | null = null
let mfaEnrollmentPending = false

/**
 * Runs when the server refuses everything until this account sets up two-step verification. A
 * refusal that arrives before the router can register (while the session is being restored) is
 * kept and handled as soon as a handler is registered.
 */
export function registerMfaEnrollmentHandler(handler: (() => void) | null): void {
  mfaEnrollmentHandler = handler
  if (handler && mfaEnrollmentPending) {
    mfaEnrollmentPending = false
    handler()
  }
}

export function notifyMfaEnrollmentRequired(): void {
  if (mfaEnrollmentHandler) mfaEnrollmentHandler()
  else mfaEnrollmentPending = true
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

interface WriteTraits {
  /** The caller keeps this write's Idempotency-Key for the next try, so the server applies the two only once. */
  repeatable?: boolean
  /** Sent like a write, but nothing the person would look for afterwards depends on it. */
  savesNothing?: boolean
}

/** What to do when a write went out and no answer came back. Null when there is nothing that can have been saved. */
const adviceAfterLostWrite = (method: string, { repeatable, savesNothing }: WriteTraits): string | null => {
  if (savesNothing || !UNSAFE_METHODS.has(method)) return null
  return repeatable ? 'Try again without changing anything: it will not be saved twice.' : 'Check before you try again.'
}

/** A write followed until it is answered. Before it goes out nothing can have been saved, so nothing has to be checked. */
interface SentWrite {
  /** What to do when no answer comes back. */
  readonly advice: string
  isOut: boolean
}

const followed = (advice: string | null): SentWrite | null => (advice === null ? null : { advice, isOut: false })

const unsureOf = (what: string, advice: string, retryable = true) =>
  new UserFacingError(`${what}, so this may or may not have been saved. ${advice}`, { retryable, unsure: true })

const unreadable = ({ advice }: SentWrite) => unsureOf('The answer of the server could not be read', advice)

/** Runs `work` under a deadline, keeping the caller's own abort signal working. */
async function withDeadline<T>(
  callerSignal: AbortSignal | null | undefined,
  timeoutMs: number,
  work: (signal: AbortSignal) => Promise<T>,
  write: SentWrite | null = null,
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
      throw write?.isOut ? unsureOf('The server took too long to respond', write.advice) : new UserFacingError('The server took too long to respond. Try again.', { retryable: true })
    }
    throw err
  } finally {
    clearTimeout(timer)
    callerSignal?.removeEventListener('abort', forwardAbort)
  }
}

/**
 * Stops a request about records when this tab moves to other access or signs out, and drops an answer that still
 * arrives: it belongs to the access it was asked under.
 */
async function inCompartment<T>(callerSignal: AbortSignal | null | undefined, write: SentWrite | null, work: (signal: AbortSignal) => Promise<T>): Promise<T> {
  const left = compartmentSignal()
  const changed = () => {
    const what = 'You signed out or your access changed before this finished'
    // The same try may no longer count as the same person's, so it is not promised to be saved once
    return write?.isOut ? unsureOf(what, 'Check before you try again.', false) : new UserFacingError(`${what}.`)
  }
  try {
    const result = await work(callerSignal ? AbortSignal.any([callerSignal, left]) : left)
    if (left.aborted) throw changed()
    return result
  } catch (err) {
    // The refusal that ended the session says why itself
    if (!left.aborted || callerSignal?.aborted || err instanceof UserFacingError) throw err
    throw changed()
  }
}

interface TransmitOptions {
  /** Against the real server an unsafe call without a CSRF token fails closed after one bootstrap attempt. */
  requireCsrf: boolean
  write?: SentWrite | null
}

/** Sends one same-origin request with cookies and, on unsafe methods, the CSRF header. */
async function transmit(baseUrl: string, path: string, init: RequestInit, method: string, options: TransmitOptions): Promise<Response> {
  const headers = new Headers(init.headers)

  if (init.body !== undefined && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  // The development mock server cannot read a session, so it takes the acting member from this header.
  // The real server must never be offered a client-chosen identity.
  if (apiMode === 'local' && import.meta.env.DEV && !options.requireCsrf && signedInUser.memberId) {
    headers.set('X-Actor-Id', signedInUser.memberId)
  }

  // The server checks that the grant is live and this person's before it counts; the id alone opens nothing
  if (options.requireCsrf && signedInUser.activeGrantId) headers.set('X-Active-Grant-Id', signedInUser.activeGrantId)

  if (UNSAFE_METHODS.has(method) && !headers.has('X-CSRFToken')) {
    const token = options.requireCsrf ? await ensureCsrfToken(baseUrl) : csrfToken()
    if (token) headers.set('X-CSRFToken', token)
  }

  try {
    if (options.write) options.write.isOut = true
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
    if (options.write) throw unsureOf('The server could not be reached', `Check your connection. ${options.write.advice}`)
    throw new UserFacingError(
      import.meta.env.DEV
        ? `Could not reach API at ${baseUrl}. Make sure the API server is running.`
        : 'Could not reach the server. Check your connection and try again.',
      { retryable: true },
    )
  }
}

const VERSION_CONFLICT_CODES: ReadonlySet<string> = new Set(['stale_version', 'precondition_failed'])

function secondsToWait(response: Response): number | null {
  const asked = response.headers.get('Retry-After')?.trim() ?? ''
  return /^\d{1,6}$/.test(asked) ? Number(asked) : null
}

/** The write can have reached the server before the proxy gave up on its answer. A 503 was never passed on to it. */
const isLostAnswer = (status: number) => status === 502 || status === 504

/** For an answer without words of its own, such as a proxy's when the server behind it is away. */
const wordlessFailure = (status: number): string => {
  if (status === 502 || status === 503 || status === 504) return 'The server cannot be reached right now. Try again shortly.'
  return status >= 500 ? 'The server could not complete this. Try again shortly.' : `Request failed (${status}).`
}

async function toResult<T>(response: Response, method: string, write: SentWrite | null): Promise<T> {
  if (response.status === 401) {
    unauthorizedHandler()
    throw new UserFacingError('Your session has expired. Sign in again to continue.')
  }
  if (response.status === 403) {
    const body = (await parseJsonSafe(response)) as ApiErrorBody | null
    const code = apiErrorCode(body)
    noticeEndedAccess(response.status, body)
    if (code === 'step_up_required') throw new StepUpRequiredError()
    const budget = accessBudgetError(body)
    if (budget) throw budget
    if (code === 'mfa_enrollment_required') {
      notifyMfaEnrollmentRequired()
      throw new MfaEnrollmentRequiredError()
    }
    throw new UserFacingError(extractErrorMessage(body) ?? 'You do not have permission to perform this action.', { code })
  }
  if (response.status === 404) {
    throw new NotFoundError()
  }
  if (response.status === 412) {
    throw new ConflictError(extractConflictRecord(await parseJsonSafe(response)))
  }
  if (response.status === 409) {
    const payload = await parseJsonSafe(response)
    const record = extractConflictRecord(payload)
    const code = apiErrorCode(payload)
    const nested = typeof payload === 'object' && payload !== null ? (payload as ApiErrorBody).error : null
    const message = nested && typeof nested === 'object' ? nonBlank(nested.message) : null
    // A 409 with a coded error reports a business rule (a duplicate application, a full event);
    // only a version conflict should send the caller back to reload the record.
    if (record || (code !== null && VERSION_CONFLICT_CODES.has(code)) || !message) throw new ConflictError(record)
    throw new OutdatedRecordError(message, { code })
  }
  if (!response.ok) {
    const body = (await parseJsonSafe(response)) as ApiErrorBody | null
    const budget = response.status === 428 ? accessBudgetError(body) : null
    if (budget) throw budget
    if (response.status === 429) {
      throw new SlowDownError(extractErrorMessage(body) ?? 'Too many requests. Wait a minute, then try again.', secondsToWait(response), apiErrorCode(body))
    }
    const said = extractErrorMessage(body)
    if (!said && write && isLostAnswer(response.status)) throw unsureOf('The server did not answer', write.advice)
    const retryable = response.status === 408 || response.status === 502 || response.status === 503 || response.status === 504
    throw new UserFacingError(said ?? wordlessFailure(response.status), { retryable, code: apiErrorCode(body) })
  }
  if (response.status === 204) return undefined as T
  const parsed = await parseJsonSafe(response)
  if (parsed === null) {
    if (method === 'DELETE') return undefined as T
    if (write) throw unreadable(write)
    throw new UserFacingError('The API returned an unexpected response.')
  }
  return parsed as T
}

async function request<T>(
  baseUrl: string,
  path: string,
  init: RequestInit = {},
  { requireCsrf, ...traits }: { requireCsrf: boolean } & WriteTraits = { requireCsrf: false },
  timeoutMs = REQUEST_TIMEOUT_MS,
): Promise<T> {
  const method = (init.method ?? 'GET').toUpperCase()
  const write = followed(adviceAfterLostWrite(method, traits))
  return inCompartment(init.signal, write, async (compartment) => {
    const send = () =>
      withDeadline(
        compartment,
        timeoutMs,
        async (signal) => toResult<T>(await transmit(baseUrl, path, { ...init, signal }, method, { requireCsrf, write }), method, write),
        write,
      )
    try {
      return await send()
    } catch (err) {
      if (!(err instanceof AccessBudgetExceededError)) throw err
      if (write) write.isOut = false
      // The deadline covers each send, never the time the person spends on the check. The resend
      // carries the same headers, so a write keeps its Idempotency-Key and the server cannot apply it twice.
      if (!(await confirmForAccessBudget(err, compartment))) throw err
      return send()
    }
  })
}

const hasKey = (init: RequestInit) => new Headers(init.headers).has('Idempotency-Key')

/**
 * One call to a record endpoint of the real server, for features with their own client. It has the
 * record stores' transport, errors and access budget check, so a refusal reads the same everywhere.
 */
export const recordRequest = <T>(baseUrl: string, path: string, init: RequestInit = {}, traits: Pick<WriteTraits, 'savesNothing'> = {}): Promise<T> =>
  request<T>(baseUrl, path, init, { requireCsrf: true, repeatable: hasKey(init), ...traits })

export interface ServerRequest {
  method?: 'GET' | 'POST' | 'PATCH'
  body?: object
  /** The version being changed; sent as If-Match. */
  version?: number
  idempotencyKey?: string
  signal?: AbortSignal
}

/** One call to the real server, with every refusal turned into the error the screens already show. */
export async function serverRequest<T>(path: string, { method = 'GET', body, version, idempotencyKey, signal }: ServerRequest = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (method !== 'GET') headers['Idempotency-Key'] = idempotencyKeyFor({ idempotencyKey })
  if (version !== undefined) headers['If-Match'] = versionTag(version)
  return request<T>(
    apiBaseUrl,
    path,
    { method, headers, signal, ...(body === undefined ? {} : { body: JSON.stringify(body) }) },
    { requireCsrf: true, repeatable: givenKey({ idempotencyKey }) !== null },
  ).catch((err: unknown) => {
    if (!(err instanceof UserFacingError) || err.code !== 'precondition_required') throw err
    throw new UserFacingError('This page is missing the latest version of the record. Reload it and try again.', { code: err.code })
  })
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
export const apiFetch = (baseUrl: string, path: string, init: RequestInit = {}, timeoutMs = REQUEST_TIMEOUT_MS): Promise<RawApiResponse> =>
  rawFetch(baseUrl, path, init, timeoutMs, null)

async function rawFetch(baseUrl: string, path: string, init: RequestInit, timeoutMs: number, write: SentWrite | null): Promise<RawApiResponse> {
  const method = (init.method ?? 'GET').toUpperCase()
  return withDeadline(
    init.signal,
    timeoutMs,
    async (signal) => {
      const response = await transmit(baseUrl, path, { ...init, signal }, method, { requireCsrf: true, write })
      const body = response.status === 204 ? null : await parseJsonSafe(response)
      noticeEndedAccess(response.status, body)
      return { status: response.status, body }
    },
    write,
  )
}

/** The answer, unless it came from a server in between that lost the real one. */
function answered<T extends RawApiResponse>(res: T, write: SentWrite | null): T {
  if (write && isLostAnswer(res.status) && !apiErrorMessage(res.body)) throw unsureOf('The server did not answer', write.advice)
  return res
}

const budgetRefusal = (res: RawApiResponse) =>
  res.status === 428 || res.status === 403 ? accessBudgetError(res.body) : null

/**
 * apiFetch for record endpoints outside the record stores: an access budget refusal waits on the
 * identity check and is sent once more, as `request` does. Auth endpoints stay on plain apiFetch,
 * since the check itself posts to one of them.
 */
export async function recordFetch(baseUrl: string, path: string, init: RequestInit = {}): Promise<RawApiResponse> {
  const write = followed(adviceAfterLostWrite((init.method ?? 'GET').toUpperCase(), { repeatable: hasKey(init) }))
  return inCompartment(init.signal, write, async (signal) => {
    const send = async () => answered(await rawFetch(baseUrl, path, { ...init, signal }, REQUEST_TIMEOUT_MS, write), write)
    const res = await send()
    const budget = budgetRefusal(res)
    if (budget && write) write.isOut = false
    if (!budget || !(await confirmForAccessBudget(budget, signal))) return res
    return send()
  })
}

export interface FileResponse extends RawApiResponse {
  /** The file itself; null when the server refused, and `body` then says why. */
  bytes: ArrayBuffer | null
}

/** A large file on a slow connection takes far longer than a record request. */
export const FILE_TIMEOUT_MS = 5 * 60_000

/** recordFetch for a file. `lostWrite` is what to do when a file was sent and no answer came back; without it nothing is said about saving. */
export async function fileFetch(baseUrl: string, path: string, init: RequestInit = {}, lostWrite: string | null = null): Promise<FileResponse> {
  const method = (init.method ?? 'GET').toUpperCase()
  const write = followed(lostWrite)
  return inCompartment(init.signal, write, async (compartment) => {
    const send = async () =>
      answered(
        await withDeadline(
          compartment,
          FILE_TIMEOUT_MS,
          async (signal): Promise<FileResponse> => {
            const response = await transmit(baseUrl, path, { ...init, signal }, method, { requireCsrf: true, write })
            if (!response.ok) {
              const body = await parseJsonSafe(response)
              noticeEndedAccess(response.status, body)
              return { status: response.status, body, bytes: null }
            }
            const bytes = await response.arrayBuffer().catch((err: unknown) => {
              throw write && !signal.aborted ? unreadable(write) : err
            })
            return { status: response.status, body: null, bytes }
          },
          write,
        ),
        write,
      )
    const res = await send()
    const budget = budgetRefusal(res)
    if (budget && write) write.isOut = false
    if (!budget || !(await confirmForAccessBudget(budget, compartment))) return res
    return send()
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
  /** `id` is required by the development mock server only; in api mode the server assigns the identifier. */
  create(draft: Draft<T>, id?: string, options?: MutationOptions): Promise<T>
  update(id: string, version: number, changes: Partial<Draft<T>>, options?: MutationOptions): Promise<T>
  archive(id: string, version: number, reason: string, options?: MutationOptions): Promise<T>
  restore(id: string, version: number, options?: MutationOptions): Promise<T>
  remove(id: string, version: number, options?: MutationOptions): Promise<void>
}

/**
 * api: the server owns ids, versions and edit stamps; writes go straight out with If-Match.
 * local: the development mock server only; the client reads, stamps and PUTs whole records.
 */
export type ApiStoreMode = 'api' | 'local'

export interface ApiStoreOptions {
  mode?: ApiStoreMode
  /** api mode: the only fields a create or update may send; anything else in the draft is dropped. */
  writableFields?: readonly string[]
}

/** api when the base URL points at an /api/ path, local otherwise. */
export const defaultApiStoreMode = (baseUrl: string): ApiStoreMode =>
  /\/api(?:\/|$)/.test(baseUrl) ? 'api' : 'local'

const givenKey = (options?: MutationOptions): string | null => options?.idempotencyKey?.trim() || null

const idempotencyKeyFor = (options?: MutationOptions): string => givenKey(options) ?? newIdempotencyKey()

/** Fields only the server may set; never sent from the client in api mode. */
const SERVER_OWNED_FIELDS = ['id', 'version', 'edited', 'archivedAt', 'archiveReason'] as const

function writableBody(values: object, writableFields: readonly string[] | undefined): Record<string, unknown> {
  const source = values as Record<string, unknown>
  const allowed = writableFields ?? Object.keys(source)
  const body: Record<string, unknown> = {}
  for (const field of allowed) {
    if ((SERVER_OWNED_FIELDS as readonly string[]).includes(field)) continue
    if (Object.prototype.hasOwnProperty.call(source, field) && source[field] !== undefined) body[field] = source[field]
  }
  return body
}

/** Strong entity tag: a weak W/ tag never matches under the strong comparison If-Match requires. */
const versionTag = (version: number) => `"${version}"`

/** Accepts a bare array or a paged `{ results: [...] }` envelope. */
function listRows(payload: unknown, allowEnvelope: boolean): unknown {
  if (allowEnvelope && payload !== null && typeof payload === 'object' && !Array.isArray(payload)) {
    return (payload as { results?: unknown }).results
  }
  return payload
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
 * Creates an async REST store for an /api/v1 resource (or a collection on the development mock server)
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

  /** Development mock server only: it has no If-Match support, so the version is checked with a read first. */
  const getCurrent = async (id: string, version: number): Promise<T> => {
    const current = await request<T | null>(root, item(id)).catch((err) => {
      if (err instanceof NotFoundError) return null
      throw err
    })
    if (!current || current.version !== version) throw new ConflictError(current)
    return current
  }

  const transport: TransmitOptions = { requireCsrf: mode === 'api' }

  const list: AsyncStore<T>['list'] = async (params, signal) => {
    const payload = await request<unknown>(root, `${collection}${queryString(params)}`, signal ? { signal } : {}, transport)
    const rows = listRows(payload, mode === 'api')
    if (!Array.isArray(rows) || !rows.every(isStoredRecord)) {
      throw new UserFacingError('The API returned an unexpected list response.')
    }
    return rows as T[]
  }

  const get: AsyncStore<T>['get'] = async (id, signal) => {
    try {
      const raw = await request<unknown>(root, item(id), signal ? { signal } : {}, transport)
      return assertStoredRecord<T>(raw)
    } catch (err) {
      if (err instanceof NotFoundError) return null
      throw err
    }
  }

  if (mode === 'api') {
    const write = async (path: string, method: 'POST' | 'PATCH' | 'DELETE', version: number | null, body: unknown, opts?: MutationOptions) => {
      const headers: Record<string, string> = { 'Idempotency-Key': idempotencyKeyFor(opts) }
      if (version !== null) headers['If-Match'] = versionTag(version)
      return request<unknown>(
        root,
        path,
        {
          method,
          headers,
          ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        },
        { ...transport, repeatable: givenKey(opts) !== null },
      )
    }
    return {
      list,
      get,
      create: async (draft, _id, opts) =>
        assertStoredRecord<T>(await write(collection, 'POST', null, writableBody(draft, options.writableFields), opts)),
      update: async (id, version, changes, opts) =>
        assertStoredRecord<T>(await write(item(id), 'PATCH', version, writableBody(changes, options.writableFields), opts)),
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
      const trimmedId = (id ?? '').trim()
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
          'If-Match': versionTag(version),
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
          'If-Match': versionTag(version),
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
          'If-Match': versionTag(version),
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
          'If-Match': versionTag(version),
          'Idempotency-Key': idempotencyKeyFor(opts),
        },
      })
    },
  }
}
