import { fileFetch, recordRequest } from '@/lib/apiClient'
import { failure } from '@/lib/authHttp'
import { UserFacingError } from '@/lib/errors'
import { triggerDownload } from '@/lib/fileSave'

const kinds: Record<string, { ext: string; mime: string }> = {
  pdf: { ext: 'pdf', mime: 'application/pdf' },
  jpeg: { ext: 'jpg', mime: 'image/jpeg' },
  png: { ext: 'png', mime: 'image/png' },
  webp: { ext: 'webp', mime: 'image/webp' },
}

/** Saves a checked file to the person's device. `what` names it in a sentence, for example "receipt". */
export async function saveStoredFile(baseUrl: string, id: string, what: string): Promise<void> {
  const file = `/documents/${encodeURIComponent(id)}`
  const { file_name, kind } = await recordRequest<{ file_name: string; kind: string | null }>(baseUrl, file)
  const type = kind ? kinds[kind] : undefined
  if (!type) throw new UserFacingError(`This ${what} cannot be opened yet.`)
  const { token } = await recordRequest<{ token: string }>(baseUrl, `${file}/download-tokens`, { method: 'POST', body: '{}' })
  const answer = await fileFetch(baseUrl, `${file}/download`, { method: 'POST', body: JSON.stringify({ token }) })
  if (!answer.bytes) throw failure(answer, `The ${what} could not be opened. Try again.`)
  triggerDownload(`${file_name}.${type.ext}`, new Blob([answer.bytes], { type: type.mime }))
}
