import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApiStore } from './apiClient'
import { ConflictError, type StoredRecord } from './mockStore'
import { UserFacingError } from './errors'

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
    expect(putHeaders.get('If-Match')).toBe('W/"1"')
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
    expect(updateHeaders.get('If-Match')).toBe('W/"1"')
    expect(updateHeaders.get('Idempotency-Key')).toBeTruthy()

    await expect(store.remove('IT-1', 2)).resolves.toBeUndefined()
    const deleteHeaders = new Headers(fetchSpy.mock.calls[3][1]?.headers)
    expect(deleteHeaders.get('If-Match')).toBe('W/"2"')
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
