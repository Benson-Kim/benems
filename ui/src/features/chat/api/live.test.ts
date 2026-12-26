import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { openLive, type LiveHandlers } from './live'
import type { Envelope } from './types'

class FakeSocket {
  static readonly OPEN = 1
  static all: FakeSocket[] = []
  readyState = 0
  sent: unknown[] = []
  onopen?: () => void
  onmessage?: (event: { data: string }) => void
  onclose?: (event: { code: number }) => void
  close = vi.fn()
  readonly url: string
  readonly protocols: string[]

  constructor(url: string, protocols: string[]) {
    this.url = url
    this.protocols = protocols
    FakeSocket.all.push(this)
  }
  send(text: string) {
    this.sent.push(JSON.parse(text))
  }
  open() {
    this.readyState = FakeSocket.OPEN
    this.onopen?.()
  }
  say(frame: object) {
    this.onmessage?.({ data: JSON.stringify(frame) })
  }
}

const handlers = () => ({ onEnvelopes: vi.fn(), onRoom: vi.fn(), onGone: vi.fn(), onLive: vi.fn(), onAccessEnded: vi.fn() }) satisfies LiveHandlers

beforeEach(() => {
  vi.useFakeTimers()
  FakeSocket.all = []
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.stubGlobal('window', { location: { href: 'https://app.test/chat' } })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('names the device and the access in the handshake, and answers a ping', () => {
  openLive({ deviceId: 'd-1', grantId: 'g-1', handlers: handlers() })
  const [socket] = FakeSocket.all
  expect(socket.url).toBe('wss://app.test/ws/v1/chat?device_id=d-1')
  expect(socket.protocols).toEqual(['benems.chat.v1', 'grant.g-1'])
  socket.open()
  socket.say({ type: 'ping' })
  expect(socket.sent).toEqual([{ type: 'pong' }])
})

it('goes on after the last message it saw when the connection comes back', () => {
  const on = handlers()
  const live = openLive({ deviceId: 'd-1', grantId: 'g-1', handlers: on })
  FakeSocket.all[0].open()
  live.follow('r-1', 4)
  FakeSocket.all[0].say({ type: 'envelopes', room_id: 'r-1', items: [{ seq: 5 }, { seq: 6 }] as Envelope[] })
  FakeSocket.all[0].onclose?.({ code: 1006 })
  expect(on.onLive.mock.calls).toEqual([[true], [false]])
  vi.advanceTimersByTime(2000)
  FakeSocket.all[1].open()
  expect(FakeSocket.all[1].sent).toEqual([{ type: 'follow', room_id: 'r-1', after_seq: 6 }])
})

it('waits longer after each failure, and tells when the access ended', () => {
  const on = handlers()
  openLive({ deviceId: 'd-1', grantId: 'g-1', handlers: on })
  for (let failed = 0; failed < 4; failed += 1) {
    FakeSocket.all.at(-1)?.onclose?.({ code: 4401 })
    vi.advanceTimersByTime(1000 * 2 ** (failed + 1))
  }
  expect(FakeSocket.all).toHaveLength(5)
  FakeSocket.all[4].onclose?.({ code: 4401 })
  vi.advanceTimersByTime(10_000)
  expect(FakeSocket.all).toHaveLength(5)
  expect(on.onAccessEnded).toHaveBeenCalledTimes(5)
})

it('stays closed once it was ended', () => {
  const live = openLive({ deviceId: 'd-1', grantId: 'g-1', handlers: handlers() })
  live.end()
  FakeSocket.all[0].onclose?.({ code: 1000 })
  vi.advanceTimersByTime(120_000)
  expect(FakeSocket.all).toHaveLength(1)
})
