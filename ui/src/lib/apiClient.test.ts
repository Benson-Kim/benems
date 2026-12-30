import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { apiFetch, createApiStore, defaultApiStoreMode, notifyMfaEnrollmentRequired, fileFetch, recordFetch, recordRequest, registerMfaEnrollmentHandler, REQUEST_TIMEOUT_MS, serverRequest } from './apiClient'
import { registerBudgetStepUpPrompt, settleAccessBudgetCheck } from './budgetStepUp'
import { setViewAs } from './session'
import { runSessionTeardown } from './sessionTeardown'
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

  it.each([502, 504])('says after a write that only the answer may be lost: %s', async (status) => {
    vi.stubGlobal('document', { cookie: `csrftoken=${'k'.repeat(32)}` })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('<html></html>', { status, headers: { 'Content-Type': 'text/html' } }))
    const said = (work: Promise<unknown>) => work.then(() => 'saved', (err: UserFacingError) => `${err.retryable} ${err.message}`)
    const [unsure, again, look] = ['true The server did not answer, so this may or may not have been saved.', 'Try again without changing anything: it will not be saved twice.', 'Check before you try again.']
    const store = createApiStore<TestItem>('items', 'http://host.test/api/v1')
    const draft = { name: 'New' } as Omit<TestItem, 'id' | 'version' | 'archivedAt'>

    expect(await said(serverRequest('/items', { method: 'POST', body: {}, idempotencyKey: 'key-1' }))).toBe(`${unsure} ${again}`)
    expect(await said(recordRequest('/api/v1', '/items', { method: 'POST', headers: { 'Idempotency-Key': 'key-1' } }))).toBe(`${unsure} ${again}`)
    expect(await said(store.create(draft, 'IT-1', { idempotencyKey: 'key-1' }))).toBe(`${unsure} ${again}`)

    // The next try gets another key, or none, so it would be a second record
    expect(await said(serverRequest('/items', { method: 'POST', body: {} }))).toBe(`${unsure} ${look}`)
    expect(await said(recordRequest('/api/v1', '/items', { method: 'POST' }))).toBe(`${unsure} ${look}`)
    expect(await said(store.create(draft, 'IT-1'))).toBe(`${unsure} ${look}`)

    expect(await said(serverRequest('/items'))).toBe('true The server cannot be reached right now. Try again shortly.')
  })

  it('says the same when the connection is lost or the time runs out', async () => {
    vi.stubGlobal('document', { cookie: `csrftoken=${'k'.repeat(32)}` })
    const said = (work: Promise<unknown>) => work.then(() => 'saved', (err: UserFacingError) => `${err.retryable} ${err.unsure} ${err.message}`)
    const keyed = { method: 'POST' as const, body: {}, idempotencyKey: 'key-1' }
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    const lost = 'true true The server could not be reached, so this may or may not have been saved. Check your connection.'
    expect(await said(serverRequest('/items', keyed))).toBe(`${lost} Try again without changing anything: it will not be saved twice.`)
    expect(await said(recordFetch('/api/v1', '/items', { method: 'POST' }))).toBe(`${lost} Check before you try again.`)
    expect(await said(serverRequest('/items'))).toMatch(/^true false Could not reach/)

    vi.useFakeTimers()
    try {
      vi.spyOn(globalThis, 'fetch').mockImplementation(
        (_url, init) => new Promise((_answer, refuse) => init?.signal?.addEventListener('abort', () => refuse(new DOMException('Stopped', 'AbortError')))),
      )
      const late = [said(serverRequest('/items', keyed)), said(serverRequest('/items')), said(apiFetch('/api/v1', '/auth/login', { method: 'POST' }))]
      await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS)
      const slow = 'true false The server took too long to respond. Try again.'
      expect(await Promise.all(late)).toEqual([
        'true true The server took too long to respond, so this may or may not have been saved. Try again without changing anything: it will not be saved twice.',
        slow,
        slow,
      ])
    } finally {
      vi.useRealTimers()
    }
  })

  it('says nothing about saving when nothing is saved', async () => {
    vi.stubGlobal('document', { cookie: `csrftoken=${'k'.repeat(32)}` })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('', { status: 504 }))
    const looked = recordRequest('/api/v1', '/items/check', { method: 'POST' }, { savesNothing: true })
    await expect(looked).rejects.toMatchObject({ unsure: false, message: 'The server cannot be reached right now. Try again shortly.' })
    await expect(recordFetch('/api/v1', '/items', { method: 'POST' })).rejects.toMatchObject({ unsure: true })
    await expect(recordFetch('/api/v1', '/items')).resolves.toMatchObject({ status: 504 })
    await expect(apiFetch('/api/v1', '/auth/login', { method: 'POST' })).resolves.toMatchObject({ status: 504 })
  })

  it('says after a lost answer about a file what its caller knows', async () => {
    vi.stubGlobal('document', { cookie: `csrftoken=${'k'.repeat(32)}` })
    const send = (lostWrite?: string) => fileFetch('/api/v1', '/documents/d-1/content', { method: 'PUT', body: 'x' }, lostWrite)
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('<html></html>', { status: 504 }))
    await expect(send('Look first.')).rejects.toMatchObject({ unsure: true, message: 'The server did not answer, so this may or may not have been saved. Look first.' })
    await expect(send()).resolves.toMatchObject({ status: 504, bytes: null })
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    await expect(send('Look first.')).rejects.toMatchObject({ unsure: true, message: expect.stringMatching(/^The server could not be reached, .* Look first\.$/) })
    await expect(send()).rejects.toMatchObject({ unsure: false })
  })

  it('says it when access changes after a write went out, and not about a read', async () => {
    vi.stubGlobal('document', { cookie: `csrftoken=${'k'.repeat(32)}` })
    vi.spyOn(globalThis, 'fetch').mockImplementation((_url, init) => new Promise((_answer, refuse) => init?.signal?.addEventListener('abort', () => refuse(new DOMException('Stopped', 'AbortError')))))
    const said = (work: Promise<unknown>) => work.then(() => 'saved', (err: UserFacingError) => `${err.unsure} ${err.message}`)
    const both = [said(serverRequest('/items', { method: 'POST', body: {}, idempotencyKey: 'key-1' })), said(serverRequest('/items'))]
    await vi.waitFor(() => expect(globalThis.fetch).toHaveBeenCalledTimes(2))
    try {
      setViewAs({ role: 'Scholarship coordinator', scope: [{ kind: 'ORGANIZATION' }] })
      expect(await Promise.all(both)).toEqual([
        'true You signed out or your access changed before this finished, so this may or may not have been saved. Check before you try again.',
        'false You signed out or your access changed before this finished.',
      ])
    } finally {
      setViewAs(null)
    }
  })

  it('does not speak of saving when the time ran out before the write went out', async () => {
    vi.stubGlobal('document', { cookie: '' })
    vi.useFakeTimers()
    try {
      const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(
        (_url, init) => new Promise((_answer, refuse) => init?.signal?.addEventListener('abort', () => refuse(new DOMException('Stopped', 'AbortError')))),
      )
      const late = serverRequest('/items', { method: 'POST', body: {}, idempotencyKey: 'key-1' }).catch((err: unknown) => err)
      await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS)
      await expect(late).resolves.toMatchObject({ unsure: false, message: 'The server took too long to respond. Try again.' })
      expect(fetchSpy).toHaveBeenCalledOnce()
      expect(fetchSpy.mock.calls[0][0]).toContain('/config')
    } finally {
      vi.useRealTimers()
    }
  })

  it('says it when the answer to a write breaks off', async () => {
    vi.stubGlobal('document', { cookie: `csrftoken=${'k'.repeat(32)}` })
    const cut = () => new Response(new ReadableStream({ start: (stream) => stream.error(new TypeError('network error')) }), { status: 201 })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => cut())
    await expect(serverRequest('/items', { method: 'POST', body: {}, idempotencyKey: 'key-1' })).rejects.toMatchObject({ unsure: true })
    await expect(serverRequest('/items')).rejects.toThrow('The API returned an unexpected response.')
    await expect(fileFetch('/api/v1', '/documents/d-1/content', { method: 'PUT', body: 'x' }, 'Look first.')).rejects.toMatchObject({ unsure: true, message: expect.stringContaining('Look first.') })
  })

  it('says that a write turned away before the server did not reach it', async () => {
    vi.stubGlobal('document', { cookie: `csrftoken=${'k'.repeat(32)}` })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('', { status: 503 }))
    await expect(serverRequest('/items', { method: 'POST', body: {}, idempotencyKey: 'key-1' })).rejects.toThrow('The server cannot be reached right now. Try again shortly.')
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
      expect((err as UserFacingError).message).toBe('The server cannot be reached right now. Try again shortly.')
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

describe('createApiStore requests, conflicts and retries', () => {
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

  it('maps 412 without a body to ConflictError', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(null, { status: 412 }))
    const err = await createApiStore<TestItem>('items', 'http://host.test/api/v1').update('IT-1', 3, { name: 'Mine' }).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ConflictError)
    expect((err as ConflictError).current).toBeNull()
  })

  it('keeps the server message for a 409 that reports a business rule', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      jsonResponse({ error: { code: 'duplicate_application', message: 'This graduate already applied to this round.' } }, 409),
    )
    const err = await createApiStore<TestItem>('items', 'http://host.test/api/v1').create({ name: 'A' }, 'IT-1').catch((e: unknown) => e)
    expect(err).not.toBeInstanceOf(ConflictError)
    expect(err).toBeInstanceOf(UserFacingError)
    expect((err as Error).message).toBe('This graduate already applied to this round.')
    expect((err as UserFacingError).code).toBe('duplicate_application')
  })

  it('maps a 409 carrying the stored record, or a version code, to ConflictError', async () => {
    const serverCopy: TestItem = { id: 'IT-1', version: 5, archivedAt: null, name: 'Server' }
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(jsonResponse(serverCopy, 409))
      .mockResolvedValueOnce(jsonResponse({ error: { code: 'stale_version', message: 'Reload first.' } }, 409))
      .mockResolvedValueOnce(jsonResponse(null, 409))
    const store = createApiStore<TestItem>('items', 'http://host.test/api/v1')
    const withRecord = await store.update('IT-1', 3, { name: 'Mine' }).catch((e: unknown) => e)
    expect(withRecord).toBeInstanceOf(ConflictError)
    expect(((withRecord as ConflictError).current as TestItem | null)?.version).toBe(5)
    await expect(store.update('IT-1', 3, { name: 'Mine' })).rejects.toBeInstanceOf(ConflictError)
    await expect(store.update('IT-1', 3, { name: 'Mine' })).rejects.toBeInstanceOf(ConflictError)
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
  const cancel = () => settleAccessBudgetCheck(false)
  const prompt = vi.fn<(reason: AccessBudgetExceededError) => void>()
  beforeEach(() => {
    prompt.mockReset()
    prompt.mockImplementation(cancel)
    registerBudgetStepUpPrompt(prompt)
  })
  afterEach(() => {
    registerBudgetStepUpPrompt(null)
    settleAccessBudgetCheck(false)
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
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

  it('waits on the check and resends a refused write once, with the same Idempotency-Key', async () => {
    prompt.mockImplementation(() => queueMicrotask(() => settleAccessBudgetCheck(true)))
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(budget({ window: 'hour', limit: 40 }))
      .mockResolvedValueOnce(jsonResponse({ id: 'IT-1', version: 1, archivedAt: null, name: 'A' }, 201))
    const created = await createApiStore<TestItem>('items', 'http://api.test').create({ name: 'A' }, 'IT-1')
    expect(created.id).toBe('IT-1')
    expect(prompt).toHaveBeenCalledOnce()
    const keys = fetchSpy.mock.calls.map(([, init]) => new Headers(init?.headers).get('Idempotency-Key'))
    expect(keys[0]).toBeTruthy()
    expect(keys[1]).toBe(keys[0])
  })

  it('asks once for a burst of refusals and resends each', async () => {
    let verify = () => {}
    prompt.mockImplementation(() => {
      verify = () => settleAccessBudgetCheck(true)
    })
    vi.spyOn(globalThis, 'fetch').mockImplementation(() => Promise.resolve(budget({ window: 'day', limit: 200 })))
    const store = createApiStore<TestItem>('items', 'http://api.test')
    const loads = [store.list({ page: 1 }), store.list({ page: 2 })]
    await vi.waitFor(() => expect(prompt).toHaveBeenCalledOnce())
    vi.mocked(fetch).mockImplementation(() => Promise.resolve(jsonResponse([])))
    verify()
    await expect(Promise.all(loads)).resolves.toEqual([[], []])
    expect(prompt).toHaveBeenCalledOnce()
  })

  it('stops when the server still refuses after the check', async () => {
    prompt.mockImplementation(() => queueMicrotask(() => settleAccessBudgetCheck(true)))
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(() => Promise.resolve(budget({ window: 'hour', limit: 40 })))
    await expect(createApiStore<TestItem>('items', 'http://api.test').list()).rejects.toBeInstanceOf(AccessBudgetExceededError)
    expect(fetchSpy).toHaveBeenCalledTimes(2)
    expect(prompt).toHaveBeenCalledOnce()
  })

  it('stops waiting when the caller aborts', async () => {
    prompt.mockImplementation(() => {})
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(budget({ window: 'hour', limit: 40 }))
    const controller = new AbortController()
    const load = createApiStore<TestItem>('items', 'http://api.test').list(undefined, controller.signal)
    await vi.waitFor(() => expect(prompt).toHaveBeenCalledOnce())
    controller.abort()
    await expect(load).rejects.toBeDefined()
  })

  it('shows a refusal that arrived before the prompt mounted', async () => {
    registerBudgetStepUpPrompt(null)
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(budget({ window: 'hour', limit: 40 }))
      .mockResolvedValueOnce(jsonResponse([]))
    const load = createApiStore<TestItem>('items', 'http://api.test').list()
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledOnce())
    const late = vi.fn(() => settleAccessBudgetCheck(true))
    registerBudgetStepUpPrompt(late)
    await expect(load).resolves.toEqual([])
    expect(late).toHaveBeenCalledOnce()
  })

  it('gives up the wait when the session ends', async () => {
    prompt.mockImplementation(() => {})
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(budget({ window: 'hour', limit: 40 }))
    const load = createApiStore<TestItem>('items', 'http://api.test').list()
    await vi.waitFor(() => expect(prompt).toHaveBeenCalledOnce())
    runSessionTeardown()
    await expect(load).rejects.toBeInstanceOf(AccessBudgetExceededError)
    expect(fetchSpy).toHaveBeenCalledOnce()
  })

  it('gives up the wait when the signed-in identity changes without a sign-out', async () => {
    prompt.mockImplementation(() => {})
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(budget({ window: 'hour', limit: 40 }))
    const load = createApiStore<TestItem>('items', 'http://api.test').list()
    await vi.waitFor(() => expect(prompt).toHaveBeenCalledOnce())
    try {
      setViewAs({ role: 'Scholarship coordinator', scope: [{ kind: 'ORGANIZATION' }] })
      await expect(load).rejects.toThrow('your access changed before this finished')
    } finally {
      setViewAs(null)
    }
    expect(fetchSpy).toHaveBeenCalledOnce()
  })

  it('resends record calls made outside the stores after the check', async () => {
    prompt.mockImplementation(() => queueMicrotask(() => settleAccessBudgetCheck(true)))
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(budget({ window: 'hour', limit: 40 }))
      .mockResolvedValueOnce(jsonResponse({ data: [] }))
    const res = await recordFetch('http://api.test', '/grants')
    expect(res.status).toBe(200)
  })

  it('ignores the budget code on a status the server never refuses with', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(jsonResponse({ error: { code: 'access_budget_exceeded' } }, 200))
    const res = await recordFetch('http://api.test', '/grants')
    expect(res.status).toBe(200)
    expect(prompt).not.toHaveBeenCalled()
    expect(fetchSpy).toHaveBeenCalledOnce()
  })

  it('fetches a file again after the check, and only for a real budget refusal', async () => {
    vi.stubGlobal('document', { cookie: `__Host-kh_csrftoken=${'k'.repeat(32)}` })
    prompt.mockImplementation(() => queueMicrotask(() => settleAccessBudgetCheck(true)))
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(budget({ window: 'hour', limit: 40 }))
      .mockResolvedValueOnce(new Response('Name', { status: 200 }))
    const file = await fileFetch('http://api.test', '/exports/1/download', { method: 'POST' })
    expect(new TextDecoder().decode(file.bytes ?? undefined)).toBe('Name')
    expect(prompt).toHaveBeenCalledOnce()

    fetchSpy.mockResolvedValueOnce(jsonResponse({ error: { code: 'access_budget_exceeded' } }, 500))
    const failed = await fileFetch('http://api.test', '/exports/1/download', { method: 'POST' })
    expect([failed.status, failed.bytes]).toEqual([500, null])
    expect(prompt).toHaveBeenCalledOnce()
    expect(fetchSpy).toHaveBeenCalledTimes(3)
  })

  it('leaves a 500 carrying the budget code as an ordinary failure', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(jsonResponse({ error: { code: 'access_budget_exceeded', message: 'Broken.' } }, 500))
    const err = await createApiStore<TestItem>('items', 'http://api.test').list().catch((e: unknown) => e)
    expect(err).not.toBeInstanceOf(AccessBudgetExceededError)
    expect(prompt).not.toHaveBeenCalled()
  })
})
