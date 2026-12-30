import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { GlobalSearchModal } from './GlobalSearchModal'
import { Header } from './Header'

const place = vi.hoisted(() => ({ isServer: true }))
vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  get isServerApiMode() {
    return place.isServer
  },
}))
vi.mock('@/components/ui/Modal', () => ({ Modal: ({ open, children }: { open: boolean; children: ReactNode }) => open && children }))

const show = (element: ReactNode) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>{element}</MemoryRouter>
    </QueryClientProvider>,
  )
const header = () => show(<Header onMenuClick={() => undefined} />)
const signIn = (role: string) => signInSession({ memberId: 'TM-1', name: 'Amani Test', initials: 'AT', role, scope: [{ kind: 'ORGANIZATION' }] })

beforeEach(() => {
  stubMemoryStorage()
  place.isServer = true
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('what the search says it covers', () => {
  const searchWindow = () => show(<GlobalSearchModal open onClose={() => undefined} />)

  it.each([
    ['System Admin', 'Search pages and beneficiaries'],
    ['Finance officer', 'Search pages'],
  ])('is what the server can find for %s', (role, text) => {
    signIn(role)
    expect(header()).toContain(`>${text}<`)
    expect(searchWindow()).toContain(`aria-label="${text}"`)
    expect(searchWindow()).toContain(`placeholder="${text}"`)
  })

  it('names events and schools in the sample copy, which finds them', () => {
    place.isServer = false
    signIn('System Admin')
    expect(header()).toContain('>Search pages, beneficiaries, events and schools<')
  })
})

describe('the bell', () => {
  it('waits until the server has notifications', () => {
    signIn('System Admin')
    expect(header()).not.toContain('aria-label="Notifications')
    expect(header()).toContain('aria-label="Messages')
  })

  it('stays in the sample copy', () => {
    place.isServer = false
    signIn('System Admin')
    expect(header()).toContain('aria-label="Notifications')
  })
})
