import { vi } from 'vitest'

export interface SentRequest {
  method: string
  path: string
  body: unknown
  ifMatch: string | null
  key: string | null
}

export interface Reply {
  status?: number
  body?: unknown
}

type Answer = Reply | ((sent: SentRequest) => Reply)

/**
 * Test helper: answers fetch from a table of "METHOD /path?query" entries, 404 for anything else,
 * and returns every request made. Entries may be replaced while a test runs.
 */
export function stubServer(answers: Record<string, Answer>): SentRequest[] {
  const sent: SentRequest[] = []
  vi.stubGlobal('document', { cookie: `csrftoken=${'t'.repeat(40)}` })
  vi.stubGlobal('fetch', async (input: string | URL | Request, init: RequestInit = {}) => {
    init.signal?.throwIfAborted()
    const url = new URL(input instanceof Request ? input.url : String(input), 'https://app.test')
    const headers = new Headers(init.headers)
    const request: SentRequest = {
      method: init.method ?? 'GET',
      path: url.pathname.replace(/^\/api\/v1/, '') + url.search,
      body: typeof init.body === 'string' ? JSON.parse(init.body) : undefined,
      ifMatch: headers.get('If-Match'),
      key: headers.get('Idempotency-Key'),
    }
    sent.push(request)
    const answer = answers[`${request.method} ${request.path}`] ?? { status: 404, body: { code: 'not_found', message: 'Not found.' } }
    const { status = 200, body = {} } = typeof answer === 'function' ? answer(request) : answer
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  return sent
}

/** One page holding every row. */
export const listOf = (...items: unknown[]): Reply => ({ body: { items, next_cursor: null } })
