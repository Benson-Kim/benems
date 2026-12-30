import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it } from 'vitest'
import { ThreadView } from './Conversations'

type Thread = Parameters<typeof ThreadView>[0]['thread']
const mailbox = { kind: 'own' } as const
const thread = { id: 't-1', subject: 'Lunch' } as Thread
const message = { id: 'm-1', body: 'Is lunch at noon?', is_mine: false, from_staff: true, author_name: 'Amina', created_at: '2026-12-30T06:00:00Z' }

/** Rows that count as fresh stay as they are; older ones are read again as the page opens. */
const pageWith = (staleTime: number) => {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime } } })
  client.setQueryData(['threads', 'conversation', mailbox, 't-1'], { pages: [{ thread, items: [message], next_cursor: 'older' }], pageParams: [null] }, { updatedAt: Date.now() - 1000 })
  const drawn = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ThreadView mailbox={mailbox} thread={thread} canWrite onClose={() => undefined} />
    </QueryClientProvider>,
  )
  return /<button[^>]*>Show earlier messages<\/button>/.exec(drawn)?.[0]
}

it('offers earlier messages only when the conversation is not being read again', () => {
  expect(pageWith(Infinity)).toContain('aria-disabled="false"')
  expect(pageWith(0)).toContain('aria-disabled="true"')
})
