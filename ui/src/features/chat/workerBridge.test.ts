import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { startBridge } from './workerBridge'

vi.mock('./workers/chatCrypto.worker.ts?worker&url', () => ({ default: '/worker.js' }))

class FakeWorker {
  static last: FakeWorker
  onmessage?: (event: { data: unknown }) => void
  onerror?: (event: { preventDefault(): void }) => void
  postMessage = vi.fn()
  terminate = vi.fn()

  constructor() {
    FakeWorker.last = this
  }
}

beforeEach(() => {
  vi.stubGlobal('Worker', FakeWorker)
  vi.stubGlobal('window', { location: new URL('https://app.test/chat') })
})
afterEach(() => vi.unstubAllGlobals())

it('gives each answer to the question it belongs to', async () => {
  const bridge = startBridge(() => undefined)
  const first = bridge.ask('logPosition', null)
  const second = bridge.ask('standing', { room_id: 'r-1' })
  FakeWorker.last.onmessage?.({ data: { id: 2, ok: false, code: 'halted', message: 'Stopped.' } })
  FakeWorker.last.onmessage?.({ data: { id: 1, ok: true, output: { sequence: 3 } } })
  await expect(first).resolves.toEqual({ sequence: 3 })
  await expect(second).rejects.toMatchObject({ code: 'halted', message: 'Stopped.' })
})

it('leaves nobody waiting when the worker stops', async () => {
  const onEnded = vi.fn()
  const bridge = startBridge(onEnded)
  const asked = bridge.ask('logPosition', null)
  FakeWorker.last.onerror?.({ preventDefault: () => undefined })
  await expect(asked).rejects.toMatchObject({ code: 'chat_ended' })
  await expect(bridge.ask('logPosition', null)).rejects.toMatchObject({ code: 'chat_ended' })
  expect(onEnded).toHaveBeenCalledOnce()
  expect(FakeWorker.last.terminate).toHaveBeenCalledOnce()
})
