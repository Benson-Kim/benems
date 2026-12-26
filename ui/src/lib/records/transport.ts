import { recordRequest } from '@/lib/apiClient'
import type { ChangeOptions, WriteOptions } from './types'

type Param = string | number | boolean | null | undefined

/** Adds the parameters that ask for something. Blank ones and switches that are off are left out. */
export function withQuery(path: string, params: Record<string, Param>): string {
  const search = new URLSearchParams()
  for (const [name, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== '' && value !== false) search.set(name, String(value))
  }
  const query = search.toString()
  return query ? `${path}?${query}` : path
}

export const segment = (id: string) => encodeURIComponent(id)

export function createTransport(baseUrl: string) {
  const send = <T>(method: string, path: string, body: object | undefined, headers: Record<string, string>) =>
    recordRequest<T>(baseUrl, path, { method, headers, ...(body === undefined ? {} : { body: JSON.stringify(body) }) })
  return {
    read: <T>(path: string, signal?: AbortSignal) => recordRequest<T>(baseUrl, path, signal ? { signal } : {}),
    create: <T>(path: string, body: object, { key }: WriteOptions) => send<T>('POST', path, body, { 'Idempotency-Key': key }),
    change: <T>(method: 'POST' | 'PUT' | 'PATCH' | 'DELETE', path: string, body: object | undefined, { key, version }: ChangeOptions) =>
      send<T>(method, path, body, { 'Idempotency-Key': key, 'If-Match': `"${version}"` }),
  }
}
