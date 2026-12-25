import { describe, expect, it, vi } from 'vitest'
import type { ReceiptFile } from '../api/types'
import { sendReceipt, waitForCheck } from './receiptFlow'

const receipt = (own: Partial<ReceiptFile> = {}): ReceiptFile => ({ id: 'file-1', file_name: 'r.pdf', status: 'processing', refusal: null, ...own })
const file = new File(['%PDF-1.7'], 'r.pdf')

function api(...answers: ReceiptFile[]) {
  let asked = 0
  return {
    addReceipt: vi.fn(async () => receipt({ status: 'awaiting_upload' })),
    sendReceipt: vi.fn(async () => receipt()),
    getReceipt: vi.fn(async () => answers[Math.min(asked++, answers.length - 1)]),
  }
}

describe('sending a receipt', () => {
  const sending = (signal = new AbortController().signal) => ({ eventId: 'event-1', file, key: 'k1', signal, onStep: vi.fn(), onKept: vi.fn() })

  it('registers the file for the event, then sends it', async () => {
    const calls = api()
    const given = sending()
    await expect(sendReceipt(calls, given)).resolves.toBe('file-1')
    expect(calls.addReceipt).toHaveBeenCalledWith('event-1', 'r.pdf', { key: 'k1' })
    expect(calls.sendReceipt).toHaveBeenCalledWith('file-1', file, given.signal)
    expect(given.onKept).toHaveBeenCalledWith('file-1')
  })

  it('counts a file as kept only once all of it has arrived', async () => {
    const calls = api()
    calls.sendReceipt.mockRejectedValue(new Error('offline'))
    const given = sending()
    await expect(sendReceipt(calls, given)).rejects.toThrow('offline')
    expect(given.onKept).not.toHaveBeenCalled()
  })

  it.each(['queued', 'processing', 'available', 'rejected'] as const)('does not send a file again that the server already holds: %s', async (status) => {
    const calls = api()
    calls.addReceipt.mockResolvedValue(receipt({ status }))
    const given = sending()
    await expect(sendReceipt(calls, given)).resolves.toBe('file-1')
    expect(calls.sendReceipt).not.toHaveBeenCalled()
    expect(given.onKept).toHaveBeenCalledWith('file-1')
  })

  it('sends a file again when the first try stopped part way', async () => {
    const calls = api()
    calls.addReceipt.mockResolvedValue(receipt({ status: 'uploading' }))
    await sendReceipt(calls, sending())
    expect(calls.sendReceipt).toHaveBeenCalledOnce()
  })

  it('sends nothing more once the window is closed', async () => {
    const calls = api()
    await expect(sendReceipt(calls, sending(AbortSignal.abort()))).rejects.toMatchObject({ name: 'AbortError' })
    expect(calls.sendReceipt).not.toHaveBeenCalled()
  })
})

describe('waiting for the check', () => {
  const { signal } = new AbortController()

  it('asks until the file has passed', async () => {
    const calls = api(receipt({ status: 'queued' }), receipt(), receipt({ status: 'available' }))
    await expect(waitForCheck(calls, 'file-1', signal, 0)).resolves.toMatchObject({ status: 'available' })
    expect(calls.getReceipt).toHaveBeenCalledTimes(3)
  })

  it('stops at a refusal and says why', async () => {
    const calls = api(receipt({ status: 'rejected', refusal: 'malware_found' }))
    await expect(waitForCheck(calls, 'file-1', signal, 0)).rejects.toMatchObject({ code: 'receipt_refused', message: expect.stringContaining('harmful') as string })
    expect(calls.getReceipt).toHaveBeenCalledOnce()
  })

  it('gives up after a while instead of asking for ever', async () => {
    const calls = api(receipt())
    await expect(waitForCheck(calls, 'file-1', signal, 0)).rejects.toMatchObject({ code: 'receipt_pending' })
    expect(calls.getReceipt).toHaveBeenCalledTimes(60)
  })

  it('stops asking when the window is closed', async () => {
    const control = new AbortController()
    const calls = api(receipt())
    const waiting = waitForCheck(calls, 'file-1', control.signal, 60_000)
    await Promise.resolve()
    control.abort()
    await expect(waiting).rejects.toMatchObject({ name: 'AbortError' })
    expect(calls.getReceipt).toHaveBeenCalledOnce()
  })
})
