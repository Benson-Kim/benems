import { recordRequest } from '@/lib/apiClient'
import type { ChangeOptions, WriteOptions } from './types'

type Param = string | number | null | undefined

export function withQuery(path: string, params: Record<string, Param>): string {
  const search = new URLSearchParams()
  for (const [name, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== '') search.set(name, String(value))
  }
  const query = search.toString()
  return query ? `${path}?${query}` : path
}

export const segment = (id: string) => encodeURIComponent(id)

export function createTransport(baseUrl: string) {
  const send = <T>(method: string, path: string, body: unknown, headers: Record<string, string>) =>
    recordRequest<T>(baseUrl, path, { method, headers, body: JSON.stringify(body) })
  return {
    read: <T>(path: string, signal?: AbortSignal) => recordRequest<T>(baseUrl, path, signal ? { signal } : {}),
    /** A question too long for an address. It changes nothing, so it needs no key. */
    ask: <T>(path: string, body: unknown) => recordRequest<T>(baseUrl, path, { method: 'POST', body: JSON.stringify(body) }, { savesNothing: true }),
    create: <T>(path: string, body: unknown, { key }: WriteOptions) => send<T>('POST', path, body, { 'Idempotency-Key': key }),
    change: <T>(method: 'POST' | 'PATCH', path: string, body: unknown, { key, version }: ChangeOptions) =>
      send<T>(method, path, body, { 'Idempotency-Key': key, 'If-Match': `"${version}"` }),
  }
}
