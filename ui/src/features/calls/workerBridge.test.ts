// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { canProtectMedia, startMediaCrypto } from './workerBridge'

vi.mock('./workers/mediaCrypto.worker.ts?worker&url', () => ({ default: '/worker.js' }))

class FakeWorker {
  static last: FakeWorker
  onmessage?: (event: { data: unknown }) => void
  onerror?: (event: { preventDefault(): void }) => void
  postMessage = vi.fn()
  terminate = vi.fn()

  constructor() {
    FakeWorker.last = this
  }
  say = (data: unknown) => this.onmessage?.({ data })
  told = (kind: string) => this.postMessage.mock.calls.map(([message]) => message as Record<string, unknown>).filter((message) => message.kind === kind)
}

class FakeTransform {
  readonly options: unknown
  constructor(_worker: unknown, options: unknown) {
    this.options = options
  }
}

const ports: MessagePort[] = []
const handlers = { onStanding: vi.fn(), onStopped: vi.fn() }
const start = () => startMediaCrypto('call', (port) => ports.push(port), handlers)

beforeEach(() => {
  vi.stubGlobal('Worker', FakeWorker)
  vi.stubGlobal('window', { location: new URL('https://app.test/calls/call') })
})
afterEach(() => {
  ports.splice(0).forEach((port) => port.close())
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

it('passes on one end of the channel for keys and gives the worker the other', () => {
  start()
  expect(ports).toHaveLength(1)
  const [message, transfer] = FakeWorker.last.postMessage.mock.calls[0]
  expect(message).toEqual({ kind: 'open', call_session_id: 'call' })
  expect(transfer).toEqual([expect.any(MessagePort)])
})

it('has begun only once the worker counts frames of that very connection', async () => {
  const crypto = start()
  const begun = vi.fn()
  const waiting = crypto.begin(2).then(begun)
  FakeWorker.last.say({ kind: 'begun', rejoin_seq: 1 })
  await Promise.resolve()
  expect(begun).not.toHaveBeenCalled()
  FakeWorker.last.say({ kind: 'begun', rejoin_seq: 2 })
  await waiting
  expect(begun).toHaveBeenCalledOnce()
})

it('leaves nobody waiting when the worker stops', async () => {
  const crypto = start()
  const waiting = crypto.begin(0)
  FakeWorker.last.onerror?.({ preventDefault: () => undefined })
  await expect(waiting).rejects.toThrow('closed')
  await expect(crypto.begin(1)).rejects.toThrow('closed')
  expect(handlers.onStopped).toHaveBeenCalledOnce()
  expect(FakeWorker.last.terminate).toHaveBeenCalledOnce()
})

describe('leading frames through the worker', () => {
  it('takes the streams of a sender where there are any, and only once', () => {
    const createEncodedStreams = vi.fn(() => ({ readable: new ReadableStream(), writable: new WritableStream() }))
    const sender = { createEncodedStreams } as unknown as RTCRtpSender
    const crypto = start()
    crypto.protectSender(sender, 'audio')
    crypto.protectSender(sender, 'audio')
    expect(createEncodedStreams).toHaveBeenCalledOnce()
    expect(FakeWorker.last.told('pipe')).toMatchObject([{ pipe: { direction: 'send', media: 'audio' } }])
  })

  it('uses a transform elsewhere, and says anew who a receiver belongs to', () => {
    vi.stubGlobal('RTCRtpScriptTransform', FakeTransform)
    const receiver = {} as RTCRtpReceiver
    const crypto = start()
    crypto.protectReceiver(receiver, 'video', 'a:1')
    const { transform } = receiver
    crypto.protectReceiver(receiver, 'video', 'b:2')
    expect(transform).toMatchObject({ options: { direction: 'receive', media: 'video' } })
    expect(receiver.transform).toBe(transform)
    expect(FakeWorker.last.told('point').map(({ identity }) => identity)).toEqual(['a:1', 'b:2'])
  })

  it('refuses in a browser that can do neither', () => {
    expect(canProtectMedia()).toBe(false)
    expect(() => start().protectSender({} as RTCRtpSender, 'audio')).toThrow('cannot encrypt')
    vi.stubGlobal('RTCRtpScriptTransform', FakeTransform)
    expect(canProtectMedia()).toBe(true)
  })
})
