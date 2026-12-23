import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApiStore, defaultApiStoreMode, notifyMfaEnrollmentRequired, registerMfaEnrollmentHandler, REQUEST_TIMEOUT_MS } from './apiClient'
import { ConflictError, type StoredRecord } from './mockStore'
import { AccessBudgetExceededError, StepUpRequiredError, UserFacingError } from './errors'

interface TestItem extends StoredRecord {
  name: string
}

const jsonResponse = (body: unknown, status = 200) =>
  new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: status === 204 ? {} : { 'Content-Type': 'application/json' },
  })

describe('createApiStore', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('returns null on 404 for get()', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(jsonResponse({ message: 'Missing' }, 404))
    const store = createApiStore<TestItem>('items', 'http://api.test')
    await expect(store.get('IT-404')).resolves.toBeNull()
  })

  it('extracts StoredRecord from direct 409 body and wrapped { current } 409 envelope', async () => {
    const serverCopy: TestItem = { id: 'IT-1', version: 3, archivedAt: null, name: 'Server copy' }
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ id: 'IT-1', version: 1, archivedAt: null, name: 'Old' }, 200))
      .mockResolvedValueOnce(jsonResponse({ code: 'conflict', current: serverCopy }, 409))

    const store = createApiStore<TestItem>('items', 'http://api.test')
    try {
      await store.update('IT-1', 1, { name: 'Client edit' })
      expect.unreachable('Expected ConflictError')
    } catch (err) {
      expect(err).toBeInstanceOf(ConflictError)
      expect(((err as ConflictError).current as TestItem | null)?.version).toBe(3)
    }
  })

  it('returns ConflictError(null) when 409 body is an error object instead of a StoredRecord', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ id: 'IT-1', version: 1, archivedAt: null, name: 'Old' }, 200))
      .mockResolvedValueOnce(jsonResponse({ detail: 'Version mismatch' }, 409))

    const store = createApiStore<TestItem>('items', 'http://api.test')
    try {
      await store.update('IT-1', 1, { name: 'Client edit' })
      expect.unreachable('Expected ConflictError')
    } catch (err) {
      expect(err).toBeInstanceOf(ConflictError)
      expect((err as ConflictError).current).toBeNull()
    }
  })

  it('maps 401 and 403 to clear UserFacingError messages', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ detail: 'Unauthorized' }, 401))
      .mockResolvedValueOnce(jsonResponse({ detail: 'Role cannot edit budgets.' }, 403))

    const store = createApiStore<TestItem>('items', 'http://api.test')
    await expect(store.list()).rejects.toThrow('Your session has expired. Sign in again to continue.')
    await expect(store.list()).rejects.toThrow('Role cannot edit budgets.')
  })

  it('sends If-Match on PUT and Idempotency-Key on POST/archive/restore', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ id: 'IT-1', version: 1, archivedAt: null, name: 'Alpha' }, 201))
      .mockResolvedValueOnce(jsonResponse({ id: 'IT-1', version: 1, archivedAt: null, name: 'Alpha' }, 200))
      .mockResolvedValueOnce(jsonResponse({ id: 'IT-1', version: 2, archivedAt: '2026-12-21T00:00:00Z', name: 'Alpha' }, 200))

    const store = createApiStore<TestItem>('items', 'http://api.test')
    await store.create({ name: 'Alpha' }, 'IT-1')
    const postHeaders = new Headers(fetchSpy.mock.calls[0][1]?.headers)
    expect(postHeaders.get('Idempotency-Key')).toBeTruthy()

    await store.archive('IT-1', 1, 'Done')
    const putHeaders = new Headers(fetchSpy.mock.calls[2][1]?.headers)
    expect(putHeaders.get('If-Match')).toBe('"1"')
    expect(putHeaders.get('Idempotency-Key')).toBeTruthy()
  })

  it('refuses remove() on an unarchived record before issuing DELETE', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ id: 'IT-1', version: 1, archivedAt: null, name: 'Active' }, 200))

    const store = createApiStore<TestItem>('items', 'http://api.test')
    await expect(store.remove('IT-1', 1)).rejects.toBeInstanceOf(UserFacingError)
    expect(fetchSpy).toHaveBeenCalledTimes(1)
  })

  it('rethrows AbortError without converting it to a server-unreachable UserFacingError', async () => {
    const abortErr = new DOMException('Aborted', 'AbortError')
    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(abortErr)
    const controller = new AbortController()
    controller.abort()

    const store = createApiStore<TestItem>('items', 'http://api.test')
    await expect(store.list(undefined, controller.signal)).rejects.toBe(abortErr)
  })

  it('rejects malformed or non-array 200 OK responses with UserFacingError', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response('<html>proxy error</html>', { status: 200 }))
      .mockResolvedValueOnce(jsonResponse({ notAnArray: true }, 200))

    const store = createApiStore<TestItem>('items', 'http://api.test')
    await expect(store.list()).rejects.toBeInstanceOf(UserFacingError)
    await expect(store.list()).rejects.toBeInstanceOf(UserFacingError)
  })

  it('accepts 200 OK with empty body on DELETE and sends Idempotency-Key on update/remove', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ id: 'IT-1', version: 1, archivedAt: null, name: 'Old' }, 200))
      .mockResolvedValueOnce(jsonResponse({ id: 'IT-1', version: 2, archivedAt: null, name: 'New' }, 200))
      .mockResolvedValueOnce(jsonResponse({ id: 'IT-1', version: 2, archivedAt: '2026-12-20T00:00:00Z', name: 'New' }, 200))
      .mockResolvedValueOnce(new Response('', { status: 200 }))

    const store = createApiStore<TestItem>('items', 'http://api.test')
    await store.update('IT-1', 1, { name: 'New' })
    const updateHeaders = new Headers(fetchSpy.mock.calls[1][1]?.headers)
    expect(updateHeaders.get('If-Match')).toBe('"1"')
    expect(updateHeaders.get('Idempotency-Key')).toBeTruthy()

    await expect(store.remove('IT-1', 2)).resolves.toBeUndefined()
    const deleteHeaders = new Headers(fetchSpy.mock.calls[3][1]?.headers)
    expect(deleteHeaders.get('If-Match')).toBe('"2"')
    expect(deleteHeaders.get('Idempotency-Key')).toBeTruthy()
  })

  it('rejects empty record IDs and invalid StoredRecord payloads from API responses', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse([{ bad: true }], 200))
      .mockResolvedValueOnce(jsonResponse({ bad: true }, 200))

    const store = createApiStore<TestItem>('items', 'http://api.test')
    await expect(store.get('   ')).rejects.toBeInstanceOf(UserFacingError)
    await expect(store.list()).rejects.toBeInstanceOf(UserFacingError)
    await expect(store.get('IT-1')).rejects.toBeInstanceOf(UserFacingError)
  })

  it('marks 5xx and network errors retryable, keeps 4xx non-retryable, and ignores non-string error details', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ detail: ['not', 'a', 'string'] }, 503))
      .mockResolvedValueOnce(jsonResponse({ detail: { nested: true } }, 403))

    const store = createApiStore<TestItem>('/items/', 'http://api.test')
    try {
      await store.list()
      expect.unreachable('Expected 503 error')
    } catch (err) {
      expect(err).toBeInstanceOf(UserFacingError)
      expect((err as UserFacingError).retryable).toBe(true)
      expect((err as UserFacingError).message).toBe('Request failed (503).')
    }

    try {
      await store.list()
      expect.unreachable('Expected 403 error')
    } catch (err) {
      expect(err).toBeInstanceOf(UserFacingError)
      expect((err as UserFacingError).retryable).toBe(false)
      expect((err as UserFacingError).message).toBe('You do not have permission to perform this action.')
    }
  })
})

describe('createApiStore hardening', () => {
  beforeEach(() => {
    vi.stubGlobal('document', { cookie: `csrftoken=${'k'.repeat(32)}` })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  const headerOf = (init: RequestInit | undefined, name: string) => new Headers(init?.headers).get(name)

  it('refuses an empty or whitespace base URL', () => {
    expect(() => createApiStore<TestItem>('items', '')).toThrow(UserFacingError)
    expect(() => createApiStore<TestItem>('items', '   ')).toThrow(UserFacingError)
  })

  it('maps 412 Precondition Failed to ConflictError with the server copy', async () => {
    const serverCopy: TestItem = { id: 'IT-1', version: 4, archivedAt: null, name: 'Server' }
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(jsonResponse({ current: serverCopy }, 412))
    const store = createApiStore<TestItem>('items', 'http://host.test/api/v1')
    const err = await store.update('IT-1', 3, { name: 'Mine' }).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ConflictError)
    expect(((err as ConflictError).current as TestItem | null)?.version).toBe(4)
  })

  it('reuses a caller-supplied idempotency key across retries and generates one otherwise', async () => {
    const saved: TestItem = { id: 'IT-1', version: 2, archivedAt: null, name: 'Saved' }
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse({ message: 'busy' }, 503))
      .mockResolvedValueOnce(jsonResponse(saved))
      .mockResolvedValueOnce(jsonResponse(saved))
    const store = createApiStore<TestItem>('items', 'http://host.test/api/v1')
    await expect(store.update('IT-1', 1, { name: 'Saved' }, { idempotencyKey: 'key-123' })).rejects.toBeInstanceOf(UserFacingError)
    await store.update('IT-1', 1, { name: 'Saved' }, { idempotencyKey: 'key-123' })
    await store.update('IT-1', 1, { name: 'Saved' })
    const keys = fetchSpy.mock.calls.map(([, init]) => headerOf(init, 'Idempotency-Key'))
    expect(keys[0]).toBe('key-123')
    expect(keys[1]).toBe('key-123')
    expect(keys[2]).toBeTruthy()
    expect(keys[2]).not.toBe('key-123')
  })

  it('picks api mode for /api/ base URLs and the local mock server otherwise', () => {
    expect(defaultApiStoreMode('https://benems.example/api/v1')).toBe('api')
    expect(defaultApiStoreMode('/api')).toBe('api')
    expect(defaultApiStoreMode('http://127.0.0.1:3001')).toBe('local')
  })

  it('in api mode writes directly with If-Match and no read-before-write or client-stamped fields', async () => {
    const saved: TestItem = { id: 'IT-9', version: 6, archivedAt: null, name: 'After' }
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => jsonResponse(saved))
    const store = createApiStore<TestItem>('items', 'http://host.test/api/v1')

    await store.update('IT-9', 5, { name: 'After', version: 99, edited: { by: 'x', at: 'y', version: 99 } } as Partial<TestItem>)
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    const [url, init] = fetchSpy.mock.calls[0]
    expect(url).toBe('http://host.test/api/v1/items/IT-9')
    expect(init?.method).toBe('PATCH')
    expect(headerOf(init, 'If-Match')).toBe('"5"')
    expect(JSON.parse(String(init?.body))).toEqual({ name: 'After' })

    fetchSpy.mockClear()
    await store.create({ name: 'New' } as Omit<TestItem, 'id' | 'version' | 'archivedAt'>, 'CLIENT-ID')
    const [createUrl, createInit] = fetchSpy.mock.calls[0]
    expect(createUrl).toBe('http://host.test/api/v1/items')
    expect(createInit?.method).toBe('POST')
    expect(headerOf(createInit, 'If-Match')).toBeNull()
    const createBody = JSON.parse(String(createInit?.body)) as Record<string, unknown>
    expect(createBody).toEqual({ name: 'New' })

    fetchSpy.mockClear()
    await store.archive('IT-9', 6, ' No longer needed ')
    expect(fetchSpy.mock.calls[0][0]).toBe('http://host.test/api/v1/items/IT-9/archive')
    expect(fetchSpy.mock.calls[0][1]?.method).toBe('POST')
    expect(headerOf(fetchSpy.mock.calls[0][1], 'If-Match')).toBe('"6"')
    expect(JSON.parse(String(fetchSpy.mock.calls[0][1]?.body))).toEqual({ reason: 'No longer needed' })

    fetchSpy.mockClear()
    fetchSpy.mockResolvedValueOnce(new Response(null, { status: 204 }))
    await store.remove('IT-9', 7)
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(fetchSpy.mock.calls[0][1]?.method).toBe('DELETE')
    expect(headerOf(fetchSpy.mock.calls[0][1], 'If-Match')).toBe('"7"')
  })

  it('keeps local mode when asked explicitly, reading before it writes', async () => {
    const current: TestItem = { id: 'IT-2', version: 1, archivedAt: null, name: 'Before' }
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse(current))
      .mockResolvedValueOnce(jsonResponse({ ...current, version: 2, name: 'After' }))
    const store = createApiStore<TestItem>('items', 'http://host.test/api/v1', { mode: 'local' })
    await store.update('IT-2', 1, { name: 'After' })
    expect(fetchSpy.mock.calls.map(([, init]) => init?.method)).toEqual(['GET', 'PUT'])
  })
})

describe('request deadline', () => {
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  const hangUntilAborted = (_url: RequestInfo | URL, init?: RequestInit) =>
    new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
    })

  it('gives up after REQUEST_TIMEOUT_MS with a retryable error', async () => {
    vi.useFakeTimers()
    vi.spyOn(globalThis, 'fetch').mockImplementation(hangUntilAborted)
    const store = createApiStore<TestItem>('items', 'http://host.test/api/v1')
    const pending = store.get('IT-1').catch((e: unknown) => e)
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS)
    const err = await pending
    expect(err).toBeInstanceOf(UserFacingError)
    expect((err as UserFacingError).retryable).toBe(true)
  })

  it('still passes a caller abort through as an AbortError', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(hangUntilAborted)
    const store = createApiStore<TestItem>('items', 'http://host.test/api/v1')
    const controller = new AbortController()
    const pending = store.list(undefined, controller.signal).catch((e: unknown) => e)
    controller.abort()
    const err = await pending
    expect(err).toBeInstanceOf(DOMException)
    expect((err as DOMException).name).toBe('AbortError')
  })
})


describe('two-step enrolment redirect', () => {
  it('holds a refusal that arrives before the router registers, then hands it over once', () => {
    registerMfaEnrollmentHandler(null)
    notifyMfaEnrollmentRequired()
    const handler = vi.fn()
    registerMfaEnrollmentHandler(handler)
    expect(handler).toHaveBeenCalledTimes(1)
    registerMfaEnrollmentHandler(null)
    registerMfaEnrollmentHandler(handler)
    expect(handler).toHaveBeenCalledTimes(1)
    registerMfaEnrollmentHandler(null)
  })
})

describe('access budget refusal', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  const budget = (details: unknown) => jsonResponse({ status: 428, error: { code: 'access_budget_exceeded', message: 'Too many.', details } }, 428)

  it('turns the budget code into a step-up refusal on reads, with its window and limit', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(budget({ window: 'hour', limit: 40 }))
    const err = await createApiStore<TestItem>('items', 'http://api.test').list().catch((e: unknown) => e)
    expect(err).toBeInstanceOf(AccessBudgetExceededError)
    expect(err).toBeInstanceOf(StepUpRequiredError)
    expect((err as AccessBudgetExceededError).window).toBe('hour')
    expect((err as AccessBudgetExceededError).limit).toBe(40)
    expect((err as Error).message).toContain('in the last hour')
  })

  it('ignores details it cannot read', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(budget({ window: 'week', limit: -1 }))
    const err = (await createApiStore<TestItem>('items', 'http://api.test').get('IT-1').catch((e: unknown) => e)) as AccessBudgetExceededError
    expect(err.window).toBeNull()
    expect(err.limit).toBeNull()
    expect(err.message).toContain('recently')
  })

  it('leaves a 428 for a missing If-Match as an ordinary refusal', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(jsonResponse({ status: 428, error: { code: 'precondition_required', message: 'Send If-Match.' } }, 428))
    const err = await createApiStore<TestItem>('items', 'http://api.test').list().catch((e: unknown) => e)
    expect(err).not.toBeInstanceOf(StepUpRequiredError)
    expect((err as Error).message).toBe('Send If-Match.')
  })
})
