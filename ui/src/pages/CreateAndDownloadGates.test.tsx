import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { Events } from './Events'
import { MissionTrips } from './MissionTrips'
import { ReportCardResultsCard } from '@/components/education/ReportCardResultsCard'
import type { DutyScope } from '@/lib/missionTypes'
import { setViewAs } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'

const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const oneEvent: DutyScope[] = [{ kind: 'EVENT', eventId: 'MT-2027' }]

const render = (node: ReactNode) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  )

beforeEach(() => {
  stubMemoryStorage()
})

afterEach(() => {
  setViewAs(null)
  vi.unstubAllGlobals()
})

describe('creating events and mission trips needs organisation-wide access', () => {
  it('offers New event and New mission trip only to a coordinator with organisation scope', () => {
    setViewAs({ role: 'Mission coordinator', scope: org })
    expect(render(<Events />)).toContain('New event')
    expect(render(<MissionTrips />)).toContain('New mission trip')

    setViewAs({ role: 'Mission coordinator', scope: oneEvent })
    expect(render(<Events />)).not.toContain('New event')
    expect(render(<MissionTrips />)).not.toContain('New mission trip')
  })
})

describe('education document downloads need export permission', () => {
  const doc = { id: 'D-1', name: 'Term 1 report', category: 'Report Card', uploadedBy: 'Grace', date: '1 Apr 2025', size: '1 MB' } as const

  it('shows the download menu only to someone who may export', () => {
    setViewAs({ role: 'Records steward', scope: org })
    expect(render(<ReportCardResultsCard documents={[doc]} />)).toContain('aria-label="Download document"')

    setViewAs({ role: 'School liaison', scope: org })
    const html = render(<ReportCardResultsCard documents={[doc]} />)
    expect(html).toContain('View Document')
    expect(html).not.toContain('aria-label="Download document"')
  })
})
