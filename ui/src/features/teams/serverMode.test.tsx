import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DutyScope } from '@/lib/missionTypes'
import { signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import type { ScopeKind } from '@/lib/scopeKinds'
import { TaskFields } from './components/TaskFields'
import { TeamWorkspace, VolunteersWorkspace } from './index'
import { taskDraft } from './model/drafts'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const oneEvent: DutyScope[] = [{ kind: 'EVENT', eventId: 'event-1' }]
const signIn = (role: string, scope: DutyScope[]) => signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role, scope })

const render = (page: React.ReactNode, link = '/') =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[link]}>{page}</MemoryRouter>
    </QueryClientProvider>,
  )

beforeEach(() => {
  stubMemoryStorage()
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('against the server', () => {
  it('shows none of the browser’s own records', () => {
    signIn('System Admin', org)
    const pages = render(<TeamWorkspace />) + render(<VolunteersWorkspace />) + render(<TeamWorkspace />, '/?view=tasks')
    expect(pages).toContain('Team and duties')
    expect(pages).not.toMatch(/Grace Wanjiku|Margaret Ellis|Confirm retreat hall/)
  })

  it('offers only what the person’s scope covers', () => {
    signIn('Leadership coordinator', org)
    expect(render(<TeamWorkspace />)).toContain('Add team member')
    signIn('Event coordinator', oneEvent)
    expect(render(<TeamWorkspace />)).not.toContain('Add team member')
    expect(render(<TeamWorkspace />, '/?view=duties')).toContain('Add duty')
    expect(render(<TeamWorkspace />, '/?view=tasks')).toContain('Add task')
  })

  it('offers access to part of an event only what that part allows', () => {
    const workUnder = (scopeType: ScopeKind) => {
      const access = { id: 'g-1', role: 'Retreat coordinator', scopeType, scopeRef: 'Part', parentEventRef: 'event-1', includeDescendants: false }
      const grants = [{ ...access, scopeId: 'part-1', scope: oneEvent, hasSafeguardingGrant: false, expiresAt: null }]
      signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role: access.role, scope: oneEvent, activeGrantId: 'g-1', grants })
      const draft = { ...taskDraft(null), event_id: 'event-1' }
      const form = render(<TaskFields task={null} draft={draft} disabled={false} set={() => {}} />)
      return [
        render(<TeamWorkspace />, '/?view=tasks').includes('Add task'),
        render(<TeamWorkspace />, '/?view=duties').includes('Add duty'),
        form.includes('Retreat session') && !form.includes('The whole event'),
      ]
    }
    expect(workUnder('EVENT')).toEqual([true, true, false])
    expect(workUnder('RETREAT_SESSION')).toEqual([true, false, true])
    expect(workUnder('RETREAT_DAY')).toEqual([false, false, false])
  })
})
