import { useState, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, expect, it, vi } from 'vitest'
import { stubMemoryStorage } from '@/lib/testStorage'
import { AssignOwnerModal } from './AssignOwnerModal'

vi.mock('@/components/ui/Modal', () => ({ Modal: ({ open, children }: { open: boolean; children: ReactNode }) => open && children }))
vi.mock('@/lib/teamMembers', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/teamMembers')>()),
  useTeamMembers: () => {
    const [isLoaded, setIsLoaded] = useState(false)
    if (!isLoaded) setIsLoaded(true)
  },
}))

beforeEach(() => stubMemoryStorage())

it('stays open while the members load, with the current owner among the choices', () => {
  const html = renderToStaticMarkup(<AssignOwnerModal open currentOwner="Amani Test" onClose={() => undefined} onAssign={() => undefined} />)
  expect(html).toContain('Choose who is responsible')
  expect(html).toContain('Amani Test')
})
