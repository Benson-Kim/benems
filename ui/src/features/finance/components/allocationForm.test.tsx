import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { stubMemoryStorage } from '@/lib/testStorage'
import { useAllocationMutations } from '../hooks/useAllocations'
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
  expect(html).toContain('Type at least 3 letters')
  expect(html).toContain('Search first')
  expect(html).toContain('Leave out names')
})
