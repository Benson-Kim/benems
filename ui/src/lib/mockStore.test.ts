import { afterEach, describe, expect, it, vi } from 'vitest'
import type { AsyncStore } from './apiClient'
import { UserFacingError } from './errors'
import { ConflictError, clearAllInMemoryStores, createMockStore, resetMockData, type StoredRecord } from './mockStore'

interface Item extends StoredRecord {
  label: string
}

function makeFakeRemote(initial: Item[]): { remote: AsyncStore<Item>; rows: Map<string, Item>; listCalls: () => number } {
  const rows = new Map(initial.map((r) => [r.id, { ...r }]))
  let listCount = 0
  const remote: AsyncStore<Item> = {
    list: async () => {
      listCount += 1
      return [...rows.values()]
    },
    get: async (id) => rows.get(id) ?? null,
    create: async (draft, givenId) => {
      const id = givenId ?? `ITEM-${rows.size + 1}`
      const saved: Item = { ...draft, id, version: 1, archivedAt: null }
      rows.set(id, saved)
      return saved
    },
    update: async (id, version, changes) => {
      const cur = rows.get(id) ?? null
      if (!cur || cur.version !== version) throw new ConflictError(cur)
      const saved: Item = { ...cur, ...changes, id, version: cur.version + 1 }
      rows.set(id, saved)
      return saved
    },
    archive: async (id, version, reason) => {
      const cur = rows.get(id) ?? null
      if (!cur || cur.version !== version) throw new ConflictError(cur)
      const saved: Item = { ...cur, archivedAt: '2026-12-21T00:00:00Z', archiveReason: reason, version: cur.version + 1 }
      rows.set(id, saved)
      return saved
    },
    restore: async (id, version) => {
      const cur = rows.get(id) ?? null
      if (!cur || cur.version !== version) throw new ConflictError(cur)
      const saved: Item = { ...cur, archivedAt: null, archiveReason: undefined, version: cur.version + 1 }
      rows.set(id, saved)
      return saved
    },
    remove: async (id, version) => {
      const cur = rows.get(id) ?? null
      if (!cur || cur.version !== version) throw new ConflictError(cur)
      rows.delete(id)
    },
  }
  return { remote, rows, listCalls: () => listCount }
}

describe('createMockStore dual-mode API integration', () => {
  afterEach(() => {
    resetMockData()
    vi.restoreAllMocks()
  })

  it('coalesces concurrent hydrate() and refresh() calls and notifies subscribers', async () => {
    const { remote, rows, listCalls } = makeFakeRemote([{ id: 'I-1', version: 1, archivedAt: null, label: 'One' }])
    const store = createMockStore<Item>({
      key: 'test-hydrate',
      revision: 1,
      seed: [{ id: 'SEED-1', version: 1, archivedAt: null, label: 'Seed' }],
      nextId: (taken) => `I-${taken.size + 1}`,
      apiStore: remote,
    })

    // In API mode, mock seed must not leak before hydration
    expect(store.list()).toEqual([])

    const listener = vi.fn()
    const unsubscribe = store.subscribe(listener)

    await Promise.all([store.hydrate(), store.hydrate(), store.hydrate()])
    expect(listCalls()).toBe(1)
    expect(store.get('I-1')?.label).toBe('One')

    // Remote mutation in another tab is picked up by coalesced refresh()
    rows.set('I-2', { id: 'I-2', version: 1, archivedAt: null, label: 'From tab B' })
    await Promise.all([store.refresh(), store.refresh()])
    expect(listCalls()).toBe(2)
    expect(store.get('I-2')?.label).toBe('From tab B')
    expect(listener).toHaveBeenCalledTimes(2)
    unsubscribe()
  })

  it('refreshes before createAsync() so multi-tab creates do not collide on nextId', async () => {
    const { remote, rows } = makeFakeRemote([{ id: 'I-1', version: 1, archivedAt: null, label: 'One' }])
    const store = createMockStore<Item>({
      key: 'test-create-id',
      revision: 1,
      seed: [],
      nextId: (taken) => {
        let n = 1
        while (taken.has(`I-${n}`)) n += 1
        return `I-${n}`
      },
      apiStore: remote,
    })

    await store.hydrate()
    // Another tab creates I-2 on the server
    rows.set('I-2', { id: 'I-2', version: 1, archivedAt: null, label: 'Tab B' })

    const created = await store.createAsync({ label: 'Tab A' })
    expect(created.id).toBe('I-3')
    expect(store.get('I-3')?.label).toBe('Tab A')
  })

  it('falls back to refreshOne(id) when 409 ConflictError has null current body', async () => {
    const { remote, rows } = makeFakeRemote([{ id: 'I-1', version: 1, archivedAt: null, label: 'Initial' }])
    const wrappedRemote: AsyncStore<Item> = {
      ...remote,
      update: async () => {
        // Simulate the API returning 409 with error detail only (no record body -> ConflictError(null))
        throw new ConflictError(null)
      },
    }
    const store = createMockStore<Item>({
      key: 'test-conflict-fallback',
      revision: 1,
      seed: [],
      nextId: (taken) => `I-${taken.size + 1}`,
      apiStore: wrappedRemote,
    })

    await store.hydrate()
    rows.set('I-1', { id: 'I-1', version: 4, archivedAt: null, label: 'Server v4' })

    try {
      await store.updateAsync('I-1', 1, { label: 'Stale' })
      expect.unreachable('Expected ConflictError')
    } catch (err) {
      expect(err).toBeInstanceOf(ConflictError)
      expect(((err as ConflictError).current as Item | null)?.version).toBe(4)
    }
    expect(store.get('I-1')?.version).toBe(4)
    expect(store.get('I-1')?.label).toBe('Server v4')
  })

  it('does not falsely throw ConflictError(null) when 409 fallback refreshOne(id) fails with a network error', async () => {
    const { remote } = makeFakeRemote([{ id: 'I-1', version: 1, archivedAt: null, label: 'Initial' }])
    const wrappedRemote: AsyncStore<Item> = {
      ...remote,
      update: async () => {
        throw new ConflictError(null)
      },
      get: async () => {
        throw new Error('503 Service Unavailable')
      },
    }
    const store = createMockStore<Item>({
      key: 'test-conflict-refresh-fail',
      revision: 1,
      seed: [],
      nextId: (taken) => `I-${taken.size + 1}`,
      apiStore: wrappedRemote,
    })

    await store.hydrate()
    await expect(store.updateAsync('I-1', 1, { label: 'Stale' })).rejects.toThrow(UserFacingError)
    try {
      await store.updateAsync('I-1', 1, { label: 'Stale' })
    } catch (err) {
      expect(err).not.toBeInstanceOf(ConflictError)
      expect(err).toBeInstanceOf(UserFacingError)
    }
  })

  it('throws ConflictError(null) when 409 fallback refreshOne(id) confirms the record was deleted (404)', async () => {
    const { remote, rows } = makeFakeRemote([{ id: 'I-1', version: 1, archivedAt: null, label: 'Initial' }])
    const wrappedRemote: AsyncStore<Item> = {
      ...remote,
      update: async () => {
        throw new ConflictError(null)
      },
    }
    const store = createMockStore<Item>({
      key: 'test-conflict-refresh-deleted',
      revision: 1,
      seed: [],
      nextId: (taken) => `I-${taken.size + 1}`,
      apiStore: wrappedRemote,
    })

    await store.hydrate()
    rows.delete('I-1')
    try {
      await store.updateAsync('I-1', 1, { label: 'Stale' })
      expect.unreachable('Expected ConflictError')
    } catch (err) {
      expect(err).toBeInstanceOf(ConflictError)
      expect((err as ConflictError).current).toBeNull()
    }
    expect(store.get('I-1')).toBeNull()
  })

  it('supports two-step versioned restoreAsync followed by updateAsync', async () => {
    const { remote } = makeFakeRemote([
      { id: 'I-1', version: 2, archivedAt: '2026-12-20T00:00:00Z', archiveReason: 'Old', label: 'Archived' },
    ])
    const store = createMockStore<Item>({
      key: 'test-two-step',
      revision: 1,
      seed: [],
      nextId: (taken) => `I-${taken.size + 1}`,
      apiStore: remote,
    })

    await store.hydrate()
    const restored = await store.restoreAsync('I-1', 2)
    expect(restored.version).toBe(3)
    expect(restored.archivedAt).toBeNull()

    const updated = await store.updateAsync(restored.id, restored.version, { label: 'Restored & redrafted' })
    expect(updated.version).toBe(4)
    expect(store.get('I-1')?.label).toBe('Restored & redrafted')
  })

  it('serializes concurrent createAsync() calls so Promise.all never collides on nextId', async () => {
    const { remote } = makeFakeRemote([{ id: 'I-1', version: 1, archivedAt: null, label: 'Initial' }])
    const store = createMockStore<Item>({
      key: 'test-concurrent-create',
      revision: 1,
      seed: [],
      nextId: (taken) => {
        let n = 1
        while (taken.has(`I-${n}`)) n += 1
        return `I-${n}`
      },
      apiStore: remote,
    })

    const created = await Promise.all([
      store.createAsync({ label: 'A' }),
      store.createAsync({ label: 'B' }),
      store.createAsync({ label: 'C' }),
    ])
    expect(created.map((c) => c.id)).toEqual(['I-2', 'I-3', 'I-4'])
    expect(store.list().map((r) => r.id)).toEqual(['I-1', 'I-2', 'I-3', 'I-4'])
  })

  it('ignores stale in-flight refresh() results if resetMockData() runs before resolution', async () => {
    let resolveList!: (rows: Item[]) => void
    const { remote } = makeFakeRemote([])
    const slowRemote: AsyncStore<Item> = {
      ...remote,
      list: () => new Promise<Item[]>((resolve) => { resolveList = resolve }),
    }
    const store = createMockStore<Item>({
      key: 'test-reset-race',
      revision: 1,
      seed: [],
      nextId: (taken) => `I-${taken.size + 1}`,
      apiStore: slowRemote,
    })

    const pending = store.refresh()
    resetMockData()
    resolveList([{ id: 'I-STALE', version: 1, archivedAt: null, label: 'Stale' }])
    await pending
    expect(store.list()).toEqual([])
  })

  it('aborts reads still in flight when the session ends and drops their rows', async () => {
    const { remote } = makeFakeRemote([])
    const signals: AbortSignal[] = []
    const pendingRemote: AsyncStore<Item> = {
      ...remote,
      list: (_params, signal) => {
        if (signal) signals.push(signal)
        return new Promise<Item[]>((_resolve, reject) => {
          signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
        })
      },
      get: (_id, signal) => {
        if (signal) signals.push(signal)
        return new Promise<Item | null>((_resolve, reject) => {
          signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
        })
      },
    }
    const store = createMockStore<Item>({
      key: 'test-session-abort',
      revision: 1,
      seed: [],
      nextId: (taken) => `I-${taken.size + 1}`,
      apiStore: pendingRemote,
    })

    const listing = store.refresh()
    const loadingOne = store.refreshOne('I-1')
    clearAllInMemoryStores()

    await expect(listing).rejects.toThrow('Aborted')
    await expect(loadingOne).rejects.toThrow('Aborted')
    expect(signals).toHaveLength(2)
    expect(signals.every((s) => s.aborted)).toBe(true)
    expect(store.list()).toEqual([])

    store.refresh().catch(() => undefined)
    expect(signals[2]?.aborted).toBe(false)
  })

  it('ignores stale in-flight createAsync() results if resetMockData() runs before resolution', async () => {
    let resolveCreate!: (row: Item) => void
    let markCreateStarted!: () => void
    const createStarted = new Promise<void>((resolve) => { markCreateStarted = resolve })
    const { remote } = makeFakeRemote([])
    const slowRemote: AsyncStore<Item> = {
      ...remote,
      create: () => {
        markCreateStarted()
        return new Promise<Item>((resolve) => { resolveCreate = resolve })
      },
    }
    const store = createMockStore<Item>({
      key: 'test-create-reset-race',
      revision: 1,
      seed: [],
      nextId: (taken) => `I-${taken.size + 1}`,
      apiStore: slowRemote,
    })

    const pending = store.createAsync({ label: 'Stale create' })
    await createStarted
    resetMockData()
    resolveCreate({ id: 'I-1', version: 1, archivedAt: null, label: 'Stale create' })
    await pending
    expect(store.list()).toEqual([])
  })

  it('syncs local-mode stores across tabs on storage events and cleans up the window listener', () => {
    const storageMap = new Map<string, string>()
    const handlers = new Set<(event: StorageEvent) => void>()
    const addEventListener = vi.fn((type: string, fn: (event: StorageEvent) => void) => {
      if (type === 'storage') handlers.add(fn)
    })
    const removeEventListener = vi.fn((type: string, fn: (event: StorageEvent) => void) => {
      if (type === 'storage') handlers.delete(fn)
    })
    vi.stubGlobal('window', { addEventListener, removeEventListener })
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => storageMap.get(k) ?? null,
      setItem: (k: string, v: string) => {
        storageMap.set(k, v)
      },
      removeItem: (k: string) => {
        storageMap.delete(k)
      },
    })

    try {
      const store = createMockStore<Item>({
        key: 'test-cross-tab',
        revision: 1,
        seed: [{ id: 'I-1', version: 1, archivedAt: null, label: 'Initial' }],
        nextId: (taken) => `I-${taken.size + 1}`,
        apiStore: null,
      })

      const listener = vi.fn()
      const unsubscribe = store.subscribe(listener)
      expect(addEventListener).toHaveBeenCalledWith('storage', expect.any(Function))
      expect(handlers.size).toBe(1)

      storageMap.set(
        'benems.mock.test-cross-tab',
        JSON.stringify({
          revision: 1,
          records: [{ id: 'I-1', version: 2, archivedAt: null, label: 'Updated in tab B' }],
          retired: [],
        }),
      )
      for (const fn of [...handlers]) fn({ key: 'benems.mock.test-cross-tab' } as StorageEvent)

      expect(store.get('I-1')?.label).toBe('Updated in tab B')
      expect(listener).toHaveBeenCalledTimes(1)

      unsubscribe()
      expect(removeEventListener).toHaveBeenCalledWith('storage', expect.any(Function))
      expect(handlers.size).toBe(0)
    } finally {
      vi.unstubAllGlobals()
    }
  })
})

describe('sync mutations in API mode', () => {
  it('refuse to write only the local cache when a remote store is configured', () => {
    const { remote } = makeFakeRemote([{ id: 'I-1', version: 1, archivedAt: null, label: 'Server' }])
    const store = createMockStore<Item>({ key: 'test-sync-guard', revision: 1, seed: [], nextId: () => 'I-2', apiStore: remote })
    expect(() => store.create({ label: 'x' })).toThrow(UserFacingError)
    expect(() => store.update('I-1', 1, { label: 'x' })).toThrow(UserFacingError)
    expect(() => store.archive('I-1', 1, 'reason')).toThrow(UserFacingError)
    expect(() => store.restore('I-1', 1)).toThrow(UserFacingError)
    expect(() => store.remove('I-1', 1)).toThrow(UserFacingError)
  })

  it('still allow sync mutations in local mock mode', () => {
    const store = createMockStore<Item>({ key: 'test-sync-local', revision: 1, seed: [], nextId: () => 'I-1', apiStore: null })
    const created = store.create({ label: 'Local' })
    expect(store.update(created.id, created.version, { label: 'Edited' }).label).toBe('Edited')
  })
})

