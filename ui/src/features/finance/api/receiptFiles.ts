import { fileFetch, recordRequest } from '@/lib/apiClient'
import { failure } from '@/lib/authHttp'
import { UserFacingError } from '@/lib/errors'
import { triggerDownload } from '@/lib/fileSave'
import { segment } from './transport'
import type { FinanceApi, ReceiptFile } from './types'

const FILES = '/documents'

const kinds: Record<string, { ext: string; mime: string }> = {
  pdf: { ext: 'pdf', mime: 'application/pdf' },
  jpeg: { ext: 'jpg', mime: 'image/jpeg' },
  png: { ext: 'png', mime: 'image/png' },
  webp: { ext: 'webp', mime: 'image/webp' },
}

type StoredFile = ReceiptFile & { kind: string | null }

export function createReceiptFiles(baseUrl: string): Pick<FinanceApi, 'addReceipt' | 'sendReceipt' | 'getReceipt' | 'openReceipt'> {
  const file = (id: string) => `${FILES}/${segment(id)}`
  const get = (id: string, signal?: AbortSignal) => recordRequest<StoredFile>(baseUrl, file(id), signal ? { signal } : {})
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
    openReceipt: async (id) => {
      const { file_name, kind } = await get(id)
      const type = kind ? kinds[kind] : undefined
      if (!type) throw new UserFacingError('This receipt cannot be opened yet.')
      const { token } = await recordRequest<{ token: string }>(baseUrl, `${file(id)}/download-tokens`, { method: 'POST', body: '{}' })
      const answer = await fileFetch(baseUrl, `${file(id)}/download`, { method: 'POST', body: JSON.stringify({ token }) })
      if (!answer.bytes) throw failure(answer, 'The receipt could not be opened. Try again.')
      triggerDownload(`${file_name}.${type.ext}`, new Blob([answer.bytes], { type: type.mime }))
    },
  }
}
