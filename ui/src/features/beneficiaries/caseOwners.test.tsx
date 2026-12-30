import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { AssignOwnerModal } from '@/components/beneficiary/AssignOwnerModal'
import { signInSession } from '@/lib/session'
import { stubServer } from '@/lib/testServer'
import { stubMemoryStorage } from '@/lib/testStorage'
import { caseOwnersKey, loadCaseOwners, useCaseOwners } from './caseOwners'

vi.mock('@/components/ui/Modal', () => ({ Modal: ({ open, children }: { open: boolean; children: ReactNode }) => open && children }))
vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], memberId: 'm-1', accountId: 'a-1', name: 'Sam Staff', initials: 'SS' })
})
afterEach(() => vi.unstubAllGlobals())

function markup(node: ReactNode, names?: string[]) {
  const client = new QueryClient()
  if (names) client.setQueryData(caseOwnersKey, names)
  return renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>)
}

function Names({ keep }: { keep?: string }) {
  return useCaseOwners(keep).names.join('|')
}

it('reads the names from the server', async () => {
  const sent = stubServer({ 'GET /case-owners': { body: { names: ['Asha Owner'] } } })
  await expect(loadCaseOwners()).resolves.toEqual(['Asha Owner'])
  expect(sent).toHaveLength(1)
})

it('keeps the present owner as a choice, once', () => {
  expect(markup(<Names keep="Baraka Left" />, ['Asha Owner', 'Chiku Owner'])).toBe('Asha Owner|Baraka Left|Chiku Owner')
  expect(markup(<Names keep="Asha Owner" />, ['Asha Owner'])).toBe('Asha Owner')
})

it('offers the names under Assign Owner, with no role taken from the sample people', () => {
  const html = markup(<AssignOwnerModal open onClose={() => undefined} onAssign={() => undefined} />, ['Grace Wanjiku'])
  expect(html).toContain('Grace Wanjiku')
  expect(html).toContain('Case Owner')
  expect(html).not.toContain('Scholarship coordinator')
})
