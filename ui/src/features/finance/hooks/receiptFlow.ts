import { checkedFile, sendFile, type FileStep } from '@/lib/records/files'
import type { FinanceApi, ReceiptFile } from '../api/types'

type ReceiptCalls = Pick<FinanceApi, 'addReceipt' | 'sendReceipt' | 'getReceipt'>

interface Sending {
  eventId: string
  file: File
  key: string
  signal: AbortSignal
  onStep: (step: FileStep) => void
  /** Called once the server holds the file, so a later failure never sends it twice. */
  onKept: (id: string) => void
}

export const sendReceipt = (api: ReceiptCalls, { eventId, key, ...sending }: Sending): Promise<string> =>
  sendFile({ add: () => api.addReceipt(eventId, sending.file.name, { key }), send: api.sendReceipt }, sending)

/** Waits until the server has checked the file. Only a checked file can be attached. */
export const waitForCheck = (api: ReceiptCalls, id: string, signal: AbortSignal, pauseMs?: number): Promise<ReceiptFile> => checkedFile(api.getReceipt, id, signal, pauseMs)
