import { createFileTransport } from '@/lib/records/fileTransport'
import type { FinanceApi } from './types'

export function createReceiptFiles(baseUrl: string): Pick<FinanceApi, 'addReceipt' | 'sendReceipt' | 'getReceipt' | 'openReceipt'> {
  const { add, send, get, open } = createFileTransport(baseUrl)
  return {
    addReceipt: (eventId, fileName, options) => add('receipt', fileName, { scope_type: 'EVENT', scope_id: eventId }, options),
    sendReceipt: send,
    getReceipt: get,
    openReceipt: (id) => open(id, 'receipt'),
  }
}
