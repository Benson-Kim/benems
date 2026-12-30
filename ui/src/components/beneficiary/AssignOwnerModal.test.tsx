import { useState, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, expect, it, vi } from 'vitest'
import { stubMemoryStorage } from '@/lib/testStorage'
import { caseOwnerChoices } from '@/lib/teamMembers'
import { AssignOwnerModal } from './AssignOwnerModal'

vi.mock('@/components/ui/Modal', () => ({ Modal: ({ open, children }: { open: boolean; children: ReactNode }) => open && children }))
vi.mock('@/lib/teamMembers', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/teamMembers')>()
  return {
    ...actual,
    caseOwnerChoices: vi.fn(actual.caseOwnerChoices),
    useTeamMembers: () => {
      const [isLoaded, setIsLoaded] = useState(false)
      if (!isLoaded) setIsLoaded(true)
    },
  }
})

beforeEach(() => stubMemoryStorage())

const shown = (currentOwner?: string) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <AssignOwnerModal open currentOwner={currentOwner} onClose={() => undefined} onAssign={() => undefined} />
    </QueryClientProvider>,
  )

it('stays open while the members load, with the current owner among the choices', () => {
  const html = shown('Amani Test')
  expect(html).toContain('Choose who is responsible')
  expect(html).toContain('Amani Test')
})

it('says so when nobody can be chosen', () => {
  vi.mocked(caseOwnerChoices).mockReturnValue([])
  const html = shown()
  expect(html).toContain('Nobody is listed as a case owner yet.')
  expect(html).not.toContain('Choose who is responsible')
})
