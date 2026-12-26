import { UserFacingError } from '@/lib/errors'
import type { FinanceApi, ReceiptFile } from '../api/types'
import { receiptProblem } from '../model/receipts'

export type ReceiptStep = 'sending' | 'checking'

const PAUSE_MS = 2000
/** Two minutes of asking. The file stays on the server after that, so asking again carries on. */
const MOST_ASKS = 60

const pause = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const stop = () => {
      clearTimeout(timer)
      reject(signal.reason as Error)
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', stop)
      resolve()
    }, ms)
    signal.addEventListener('abort', stop, { once: true })
  })

type ReceiptCalls = Pick<FinanceApi, 'addReceipt' | 'sendReceipt' | 'getReceipt'>

interface Sending {
  eventId: string
  file: File
  key: string
  signal: AbortSignal
  onStep: (step: ReceiptStep) => void
  /** Called once the server holds the file, so a later failure never sends it twice. */
  onKept: (id: string) => void
}

export async function sendReceipt(api: ReceiptCalls, { eventId, file, key, signal, onStep, onKept }: Sending): Promise<string> {
  onStep('sending')
  const { id, status } = await api.addReceipt(eventId, file.name, { key })
  signal.throwIfAborted()
  // A retry after a lost answer finds the file already there, and the server refuses to take it twice.
  if (status === 'awaiting_upload' || status === 'uploading') await api.sendReceipt(id, file, signal)
  onKept(id)
  return id
}

/** Waits until the server has checked the file. Only a checked file can be attached. */
export async function waitForCheck(api: ReceiptCalls, id: string, signal: AbortSignal, pauseMs = PAUSE_MS): Promise<ReceiptFile> {
  for (let asked = 0; asked < MOST_ASKS; asked += 1) {
    const receipt = await api.getReceipt(id, signal)
    const problem = receiptProblem(receipt)
    if (problem) throw new UserFacingError(problem, { code: 'receipt_refused' })
    if (receipt.status === 'available') return receipt
    await pause(pauseMs, signal)
  }
  throw new UserFacingError('The file is still being checked. It is kept, so try again in a minute.', { code: 'receipt_pending' })
}
