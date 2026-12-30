import { fileFetch, recordRequest } from '@/lib/apiClient'
import { failure } from '@/lib/authHttp'
import { UserFacingError } from '@/lib/errors'
import { triggerDownload } from '@/lib/fileSave'
import type { StoredFile } from './files'
import { segment } from './transport'
import type { WriteOptions } from './types'

const FILES = '/documents'

const kinds: Record<string, { ext: string; mime: string }> = {
  pdf: { ext: 'pdf', mime: 'application/pdf' },
  jpeg: { ext: 'jpg', mime: 'image/jpeg' },
  png: { ext: 'png', mime: 'image/png' },
  webp: { ext: 'webp', mime: 'image/webp' },
}

type FileRow = StoredFile & { kind: string | null }

/** What the file belongs to: a record, or a scope when there is no record. */
export type FileOwner = { subject_type: string; subject_id: string } | { scope_type: string; scope_id: string }

export function createFileTransport(baseUrl: string) {
  const file = (id: string) => `${FILES}/${segment(id)}`
  const get = (id: string, signal?: AbortSignal) => recordRequest<FileRow>(baseUrl, file(id), signal ? { signal } : {})
  return {
    get,
    add: (purpose: string, fileName: string, owner: FileOwner, { key }: WriteOptions) =>
      recordRequest<StoredFile>(baseUrl, FILES, {
        method: 'POST',
        headers: { 'Idempotency-Key': key },
        body: JSON.stringify({ purpose, file_name: fileName, ...owner }),
      }),
    send: async (id: string, content: File, signal?: AbortSignal) => {
      const init = { method: 'PUT', headers: { 'Content-Type': 'application/octet-stream' }, body: content }
      const answer = await fileFetch(baseUrl, `${file(id)}/content`, signal ? { ...init, signal } : init, 'Look whether the file is there before you send it again.')
      if (!answer.bytes) throw failure(answer, 'The file could not be sent. Try again.')
      return JSON.parse(new TextDecoder().decode(answer.bytes)) as StoredFile
    },
    /** Saves a copy to the person's device. `what` names the file in a message, for example "receipt". */
    open: async (id: string, what: string) => {
      const { file_name, kind } = await get(id)
      const type = kind ? kinds[kind] : undefined
      if (!type) throw new UserFacingError(`This ${what} cannot be opened yet.`)
      const { token } = await recordRequest<{ token: string }>(baseUrl, `${file(id)}/download-tokens`, { method: 'POST', body: '{}' }, { savesNothing: true })
      const answer = await fileFetch(baseUrl, `${file(id)}/download`, { method: 'POST', body: JSON.stringify({ token }) })
      if (!answer.bytes) throw failure(answer, `The ${what} could not be opened. Try again.`)
      triggerDownload(`${file_name}.${type.ext}`, new Blob([answer.bytes], { type: type.mime }))
    },
  }
}
