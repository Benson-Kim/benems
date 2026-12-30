import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { AppointDrawer } from './components/AppointDrawer'

// The real one draws into the page's body.
vi.mock('@/components/ui/SidePanel', () => ({ SidePanel: ({ children }: { children: ReactNode }) => <section>{children}</section> }))

it('says which earlier access a seat replaces and which one stays', () => {
  const html = renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <AppointDrawer workspaceId="w-1" onClose={() => undefined} />
    </QueryClientProvider>,
  )
  expect(html).toContain('the seat replaces access with the same role')
  expect(html).toMatch(/later end date, a higher level of records and access to working groups[^<]* are lost/)
  expect(html).toContain('Access with another role stays until its own end date, or until an access administrator revokes it')
  expect(html).toMatch(/treasurer, approver or observer[^<]*committee member stays/)
})
