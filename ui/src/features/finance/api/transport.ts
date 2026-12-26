import { recordRequest } from '@/lib/apiClient'
import { UserFacingError } from '@/lib/errors'
import { withQuery, type QueryValue } from '@/lib/serverRecords'
import type { ChangeOptions, CursorPage, WholeList, WriteOptions } from './types'

/** The most rows the server returns in one page. */
const PAGE_LIMIT = 100
/** The most pages one event's list reads. A longer list is cut off and says so. */
const MAX_PAGES = 20

export const segment = (id: string) => encodeURIComponent(id)

export function createTransport(baseUrl: string) {
  const send = <T>(method: string, path: string, body: object | undefined, headers: Record<string, string>) =>
    recordRequest<T>(baseUrl, path, { method, headers, ...(body === undefined ? {} : { body: JSON.stringify(body) }) })

  const read = <T>(path: string, signal?: AbortSignal) => recordRequest<T>(baseUrl, path, signal ? { signal } : {})

  const page = async <T>(path: string, params: Record<string, QueryValue>, signal?: AbortSignal) => {
    const found = await read<CursorPage<T>>(withQuery(path, params), signal)
    if (!Array.isArray(found.items)) throw new UserFacingError('The server returned a list this app cannot read.')
    return found
  }

  return {
    read,
    page,
    everything: async <T>(path: string, params: Record<string, QueryValue>, signal?: AbortSignal): Promise<WholeList<T>> => {
      const items: T[] = []
      let cursor: string | null = null
      for (let n = 0; n < MAX_PAGES; n += 1) {
        const next: CursorPage<T> = await page<T>(path, { ...params, limit: PAGE_LIMIT, cursor }, signal)
        items.push(...next.items)
        if (!next.next_cursor) return { items, isPartial: false }
        cursor = next.next_cursor
      }
      return { items, isPartial: true }
    },
    create: <T>(path: string, body: object, { key }: WriteOptions) => send<T>('POST', path, body, { 'Idempotency-Key': key }),
    change: <T>(method: 'POST' | 'PATCH' | 'DELETE', path: string, body: object | undefined, { key, version }: ChangeOptions) =>
      send<T>(method, path, body, { 'Idempotency-Key': key, 'If-Match': `"${version}"` }),
  }
}
