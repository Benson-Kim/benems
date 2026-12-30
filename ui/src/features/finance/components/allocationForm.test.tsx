import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { stubMemoryStorage } from '@/lib/testStorage'
import { useAllocationMutations } from '../hooks/useAllocations'
import { studentSearchProblem } from '../model/validation'
import { AllocationForm } from './AllocationForm'

// The real one draws into the page's body.
vi.mock('@/components/ui/SidePanel', () => ({ SidePanel: ({ children }: { children: ReactNode }) => <section>{children}</section> }))

beforeEach(() => stubMemoryStorage())

function NewAllocation() {
  const mutations = useAllocationMutations('MT-2027')
  return <AllocationForm eventId="MT-2027" mutations={mutations} isNew latest={null} onClose={() => undefined} onSaved={() => undefined} />
}

it('asks for a search before it lists anybody, and for a description without names', () => {
  const html = renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <NewAllocation />
    </QueryClientProvider>,
  )
  expect(html).toContain('Find a student or schoolchild')
  expect(html).toContain('Type at least 3 letters of the name, or the whole code')
  expect(html).toMatch(/<button[^>]*>Find</)
  expect(html).toContain('Search first')
  expect(html).toContain('Leave out names')
})

it('searches for part of a name or for a whole code, and for nothing shorter', () => {
  for (const text of ['zaw', 'KH-000123', '000123']) expect(studentSearchProblem(text)).toBeNull()
  for (const text of ['', 'za', 'z a', '%%%', 'KH-', '1', ' 12 ']) expect(studentSearchProblem(text)).toMatch(/at least 3 letters of the name, or the whole code/)
})
