// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { UserFacingError } from '@/lib/errors'
import { ConflictError } from '@/lib/storeTypes'
import { TestDevice, TestServer } from '../workers/testing'

import type { ChatApi } from './chatApi'
import { chatSession, type SessionTools } from './chatSession'
import { openLive, type LiveHandlers } from './live'
import { askOf } from './testing'
import type { Device } from './types'

const aDevice = (id: string, change: Partial<Device> = {}): Device => ({
  id, label: 'Laptop', public_key: '', enrolled_at: '2026-12-26T09:00:00Z', approved_by_passkey: false, confirmed_by_device_id: null, one_time_keys_left: 20, last_resort_used_at: null, revoked_at: null, ...change,
})

describe('one person’s conversations in a tab', () => {
  let server: TestServer
  let person: TestDevice
  let devices: Device[]
  let handlers: LiveHandlers
  let endBridge: () => void
  const follow = vi.fn()
  const unfollow = vi.fn()
  const api = {
    listDevices: vi.fn(async () => devices),
    createDevice: vi.fn(async (input: { id: string; public_key: string }) => {
      devices.push(aDevice(input.id))
      await server.addEntry('device_enrolled', person.userId, input.id, Uint8Array.from(atob(input.public_key), (letter) => letter.charCodeAt(0)))
      return devices[0]
    }),
    revokeDevice: vi.fn(async (id: string) => aDevice(id)),
    getKeyLog: vi.fn(async (after: number) => server.part(after)),
    addKeyPackages: vi.fn(async () => ({ one_time_keys_left: 20 })),
    listWelcomes: vi.fn(async () => []),
    listRooms: vi.fn(async () => []),
  }
  const passkey = vi.fn<SessionTools['passkey']>()
  const secretOf = (value: number) => new Uint8Array(32).fill(value)
  const answer = (secret: number | null) => ({
    credentialId: Uint8Array.of(7), signature: Uint8Array.of(1), authenticatorData: Uint8Array.of(2), clientData: Uint8Array.of(3), secret: secret === null ? null : secretOf(secret),
  })

  const start = () => {
    const live: typeof openLive = (asked) => {
      handlers = asked.handlers
      return { follow, unfollow, end: vi.fn() }
    }
    return chatSession(person.userId, 'g-1', {
      api: api as unknown as ChatApi,
      bridge: (onEnded) => {
        endBridge = onEnded
        return { ask: askOf(person), bindCallMediaPort: vi.fn(), end: vi.fn() }
      },
      live,
      passkey,
    })
  }

  beforeEach(() => {
    vi.clearAllMocks()
    server = new TestServer()
    person = new TestDevice(server)
    devices = []
  })

  it('has nothing to show before this browser was added, then opens and stocks its keys', async () => {
    api.addKeyPackages.mockClear()
    const session = start()
    await session.open()
    expect(session.snapshot().phase).toEqual({ kind: 'none' })
    await session.enroll('Laptop', false)
    expect(session.snapshot().phase).toMatchObject({ kind: 'ready', withPasskey: false })
    devices[0] = { ...devices[0], one_time_keys_left: 0 }
    await person.restart()
    const later = start()
    await later.open()
    expect(later.snapshot().phase.kind).toBe('ready')
    expect(api.addKeyPackages).toHaveBeenCalledWith(devices[0].id, expect.objectContaining({ length: 20 }), expect.any(String))
    later.end()
    session.end()
  })

  it('does not add the browser twice when the first answer was lost', async () => {
    const session = start()
    await session.open()
    const create = api.createDevice.getMockImplementation()
    api.createDevice.mockImplementationOnce(async (input) => {
      await create?.(input)
      throw new UserFacingError('No connection.', { retryable: true })
    })
    await expect(session.enroll('Laptop', false)).rejects.toThrow('No connection.')
    api.createDevice.mockImplementationOnce(async () => {
      throw new ConflictError(null)
    })
    await session.enroll('Laptop', false)
    expect(api.createDevice.mock.calls[0][0].id).toBe(api.createDevice.mock.calls[1][0].id)
    expect(session.snapshot().phase.kind).toBe('ready')
    session.end()
  })

  it('asks for the passkey each time, and opens only with its secret', async () => {
    const session = start()
    await session.open()
    passkey.mockResolvedValueOnce(answer(5))
    await session.enroll('Laptop', true)
    expect(session.snapshot().phase).toMatchObject({ kind: 'ready', withPasskey: true })
    session.end()

    await person.restart()
    const later = start()
    await later.open()
    expect(later.snapshot().phase).toEqual({ kind: 'locked' })
    passkey.mockResolvedValueOnce(answer(6))
    await expect(later.unlock()).rejects.toBeInstanceOf(UserFacingError)
    passkey.mockResolvedValueOnce(answer(5))
    await later.unlock()
    expect(later.snapshot().phase.kind).toBe('ready')
    later.end()
  })

  it('adds nothing when the passkey keeps no secret', async () => {
    const session = start()
    await session.open()
    passkey.mockResolvedValueOnce(answer(null))
    await expect(session.enroll('Laptop', true)).rejects.toThrow('cannot protect conversations')
    expect(api.createDevice).not.toHaveBeenCalled()
    session.end()
  })

  it('keeps what is stored when the browser was removed, until somebody clears it', async () => {
    const session = start()
    await session.open()
    await session.enroll('Laptop', false)
    devices[0] = { ...devices[0], revoked_at: '2026-12-26T10:00:00Z' }
    await person.restart()
    const later = start()
    await later.open()
    expect(later.snapshot().phase).toEqual({ kind: 'removed' })
    expect(person.main.items.size).toBeGreaterThan(0)
    await later.forget()
    expect(later.snapshot().phase).toEqual({ kind: 'none' })
    later.end()
    session.end()
  })

  it('notices that it was removed when its connection is refused, and drops its list of words', async () => {
    const session = start()
    await session.open()
    await session.enroll('Laptop', false)
    person.words.items.set('search:0', new Uint8Array(4))
    devices[0] = { ...devices[0], revoked_at: '2026-12-26T10:00:00Z' }
    handlers.onAccessEnded()
    await vi.waitFor(() => expect(session.snapshot().phase).toEqual({ kind: 'removed' }))
    await vi.waitFor(() => expect(person.words.items.size).toBe(0))
    expect(person.main.items.size).toBeGreaterThan(0)
    session.end()
  })

  it('can be cleared while it is locked, and then takes no place on the server', async () => {
    const session = start()
    await session.open()
    passkey.mockResolvedValueOnce(answer(5))
    await session.enroll('Laptop', true)
    session.end()
    await person.restart()
    const later = start()
    await later.open()
    await later.forget()
    expect(later.snapshot().phase).toEqual({ kind: 'none' })
    expect(api.revokeDevice).toHaveBeenCalledWith(devices[0].id)
    expect(person.main.items.size).toBe(0)
    later.end()
  })

  it('takes no place on the server either when it is cleared while it is open', async () => {
    const session = start()
    await session.open()
    await session.enroll('Laptop', false)
    await session.forget()
    expect(api.revokeDevice).toHaveBeenCalledWith(devices[0].id)
    expect(session.snapshot().phase).toEqual({ kind: 'none' })
    session.end()
  })

  it('opens with a warning after a second key log, and starts again when somebody says why', async () => {
    const session = start()
    await session.open()
    await session.enroll('Laptop', false)
    await server.addEntry('device_enrolled', crypto.randomUUID(), crypto.randomUUID(), new Uint8Array(65).fill(4))
    await session.followLog()
    server.log.length = 1
    await expect(session.followLog()).rejects.toMatchObject({ code: 'forked_log' })
    session.end()
    await person.restart()
    const later = start()
    await later.open()
    expect(later.snapshot()).toMatchObject({ phase: { kind: 'ready' }, isForked: true })
    await later.startLogAgain()
    expect(later.snapshot()).toMatchObject({ phase: { kind: 'ready' }, isForked: false })
    expect(await person.worker.answer('logPosition', null)).toEqual({ sequence: 1, forked: false })
    later.end()
  })

  it('hears of a new device in the key log without a live connection', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    vi.stubGlobal('document', { visibilityState: 'visible' })
    const session = start()
    try {
      await session.open()
      await session.enroll('Laptop', false)
      await person.worker.answer('peopleKeys', { user_ids: [person.userId] })
      const watcher = vi.fn()
      session.watch(watcher)
      await server.addEntry('device_enrolled', person.userId, crypto.randomUUID(), new Uint8Array(65).fill(4))
      vi.advanceTimersByTime(60_000)
      await vi.waitFor(async () => expect(await person.worker.answer('peopleKeys', { user_ids: [person.userId] })).toMatchObject([{ standing: 'changed' }]))
      expect(watcher).toHaveBeenCalledWith(null)
    } finally {
      session.end()
      vi.unstubAllGlobals()
      vi.useRealTimers()
    }
  })

  it.each([true, false])('looks for messages now and then, because a signal can get lost or never come (live: %s)', async (isLive) => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    vi.stubGlobal('document', { visibilityState: 'visible' })
    const session = start()
    try {
      await session.open()
      await session.enroll('Laptop', false)
      handlers.onLive(isLive)
      await vi.waitFor(() => expect(api.listRooms).toHaveBeenCalled())
      api.listRooms.mockClear()
      vi.advanceTimersByTime(50_000)
      expect(api.listRooms).not.toHaveBeenCalled()
      vi.advanceTimersByTime(10_000)
      await vi.waitFor(() => expect(api.listRooms).toHaveBeenCalledOnce())
    } finally {
      session.end()
      vi.unstubAllGlobals()
      vi.useRealTimers()
    }
  })

  it('stays ready through a dropped connection, and closes when the worker ends', async () => {
    const session = start()
    await session.open()
    await session.enroll('Laptop', false)
    handlers.onLive(true)
    expect(session.snapshot().isLive).toBe(true)
    handlers.onLive(false)
    expect(session.snapshot()).toMatchObject({ isLive: false, phase: { kind: 'ready' } })
    const stop = session.show('r-1', 3)
    expect(follow).toHaveBeenCalledWith('r-1', 3)
    stop()
    expect(unfollow).toHaveBeenCalledWith('r-1')
    endBridge()
    expect(session.snapshot().phase).toEqual({ kind: 'ended' })
    session.end()
  })

  it('warns when the server shows a second key log', async () => {
    const session = start()
    await session.open()
    await session.enroll('Laptop', false)
    const other = new TestServer()
    await other.addEntry('device_enrolled', crypto.randomUUID(), crypto.randomUUID(), new Uint8Array(65).fill(4))
    await other.addEntry('device_enrolled', crypto.randomUUID(), crypto.randomUUID(), new Uint8Array(65).fill(5))
    api.getKeyLog.mockImplementation(async (after: number) => other.part(after))
    await expect(session.followLog()).rejects.toMatchObject({ code: 'forked_log' })
    expect(session.snapshot().isForked).toBe(true)
    api.getKeyLog.mockImplementation(async (after: number) => server.part(after))
    session.end()
  })
})
