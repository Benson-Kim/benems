import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { RequireRole } from '@/components/portal/RequireRole'
import { PreviewAs } from '@/components/portal/PreviewAs'
import type { DutyScope } from '@/lib/missionTypes'
import { rolesForAction } from '@/lib/permissions'
import { signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { usePreviewChoice } from './hooks/usePreviewChoice'
import { hookOnce } from './testHooks'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const oneSchool: DutyScope[] = [{ kind: 'SCHOOL', schoolName: 'Test School' }]
const signIn = (role: string, scope: DutyScope[]) => signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role, scope })

const preview = <PreviewAs graduates={[{ id: 'graduate-1', name: 'Baraka Test' }]} value="" onChange={() => undefined} />

const render = (page: React.ReactNode) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>{page}</MemoryRouter>
    </QueryClientProvider>,
  )

beforeEach(() => {
  stubMemoryStorage()
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('against the server, access to part of the organization', () => {
  it('neither offers a portal preview nor asks for the graduates to choose from', () => {
    signIn('Scholarship coordinator', oneSchool)
    expect(render(preview)).not.toContain('Preview the portal as')
    const refused = hookOnce(usePreviewChoice)
    expect(refused).toMatchObject({ canPreview: false, graduateId: '' })
    expect(refused.cases?.fetchStatus).toBe('idle')

    signIn('Scholarship coordinator', org)
    expect(render(preview)).toContain('Preview the portal as')
    const offered = hookOnce(usePreviewChoice)
    expect(offered.canPreview).toBe(true)
    expect(offered.cases?.fetchStatus).toBe('fetching')
  })

  it('does not open the scholarships page', () => {
    const page = (
      <RequireRole roles={rolesForAction('scholarship.view')} action="scholarship.view">
        <p>Every application</p>
      </RequireRole>
    )
    signIn('Scholarship reviewer', oneSchool)
    expect(render(page)).not.toContain('Every application')
    signIn('School liaison', org)
    expect(render(page)).not.toContain('Every application')
    signIn('Scholarship reviewer', org)
    expect(render(page)).toContain('Every application')
  })
})
