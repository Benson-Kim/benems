import type { ReactElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { beneficiaryStore } from '@/lib/beneficiaryList'
import { fetchBeneficiaryOverview } from '@/lib/beneficiaryOverview'
import { fetchEngagementSummary } from '@/lib/engagement'
import { resetMockData } from '@/lib/mockStore'
import { setViewAs } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { changeBeneficiaryStatus } from '@/lib/statusHistory'
import { fetchBeneficiaryTimeline } from '@/lib/timeline'
import { EducationTab } from './EducationTab'
import { Engagement } from './Engagement'
import { OverviewTab } from './OverviewTab'
import { SchoolCommunications } from './SchoolCommunications'
import { TimelineTab } from './TimelineTab'

const render = (page: ReactElement, loaded: readonly (readonly [readonly unknown[], unknown])[] = []) => {
  const client = new QueryClient()
  for (const [key, data] of loaded) client.setQueryData(key, data)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>{page}</MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-28T09:00:00Z') })
  stubMemoryStorage()
  setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })
  resetMockData()
})

afterEach(() => {
  setViewAs(null)
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('what the record pages say', () => {
  it('Engagement names the month it counts and the newest record', async () => {
    const html = render(<Engagement />, [[['engagement-summary'], await fetchEngagementSummary()]])
    expect(html).toContain('counted for December 2026 only')
    expect(html).toContain('newest engagement on record is from 22 Apr 2025')
    expect(html).toContain('Over 30 days as of 28 Dec 2026')
  })

  it('Overview shows a contact that has no log entry instead of saying there was none', async () => {
    const purity = beneficiaryStore.get('BEN-2022-000203')!
    const html = render(<OverviewTab beneficiary={purity} onOpenTab={() => {}} />, [[['beneficiary', purity.id, 'overview'], await fetchBeneficiaryOverview(purity)]])
    expect(html).toContain('27 Mar 2025')
    expect(html).toContain('No details were logged for this contact.')
    expect(html).not.toContain('No contact recorded')
  })

  it('Timeline says when a change was recorded if that was not the day it took effect', async () => {
    const john = beneficiaryStore.get('BEN-2025-000123')!
    await changeBeneficiaryStatus(john, { status: 'On Hold', date: '2026-12-20', reason: '' })
    const html = render(<TimelineTab beneficiary={john} />, [[['beneficiary', john.id, 'timeline'], await fetchBeneficiaryTimeline(john)]])
    expect(html).toContain('20 Dec 2026')
    expect(html).toContain(' on 28 Dec 2026')
  })

  it('Communications does not speak of saving, which the page cannot do', () => {
    const html = render(<SchoolCommunications />)
    expect(html).toContain('This list is for reading only')
    expect(html).not.toContain('Saving a record')
  })

  it('Education lets its buttons wrap, so Export stays on a narrow screen', () => {
    const html = render(<EducationTab beneficiaryId="BEN-2025-000123" beneficiaryName="John Kamau" />)
    const buttons = /<div class="([^"]*)"><button[^>]*>(?:(?!<\/button>).)*Add Record/s.exec(html)
    expect(buttons?.[1].split(' ')).toContain('flex-wrap')
  })
})
