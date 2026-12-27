import { fileFetch, recordRequest } from '@/lib/apiClient'
import { failure } from '@/lib/authHttp'
import { saveStoredFile } from '@/lib/storedFiles'
import { segment } from './transport'
import type { FinanceApi, ReceiptFile } from './types'

const FILES = '/documents'

export function createReceiptFiles(baseUrl: string): Pick<FinanceApi, 'addReceipt' | 'sendReceipt' | 'getReceipt' | 'openReceipt'> {
  const file = (id: string) => `${FILES}/${segment(id)}`
  const get = (id: string, signal?: AbortSignal) => recordRequest<ReceiptFile>(baseUrl, file(id), signal ? { signal } : {})
  return {
    addReceipt: (eventId, fileName, { key }) =>
      recordRequest<ReceiptFile>(baseUrl, FILES, {
        method: 'POST',
        headers: { 'Idempotency-Key': key },
        body: JSON.stringify({ purpose: 'receipt', file_name: fileName, scope_type: 'EVENT', scope_id: eventId }),
      }),
    sendReceipt: async (id, content, signal) => {
      const init = { method: 'PUT', headers: { 'Content-Type': 'application/octet-stream' }, body: content }
      const answer = await fileFetch(baseUrl, `${file(id)}/content`, signal ? { ...init, signal } : init)
      if (!answer.bytes) throw failure(answer, 'The file could not be sent. Try again.')
      return JSON.parse(new TextDecoder().decode(answer.bytes)) as ReceiptFile
    },
    getReceipt: get,
    openReceipt: (id) => saveStoredFile(baseUrl, id, 'receipt'),
  }
}
