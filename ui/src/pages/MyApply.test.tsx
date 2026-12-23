import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { MyApply } from './MyApply'
import { myApplications } from '@/lib/myScholarships'
import { portalGraduates } from '@/lib/portal'
import { setViewAs } from '@/lib/session'
import { teamMemberStore } from '@/lib/teamMembers'
import { stubMemoryStorage } from '@/lib/testStorage'

const draftOwner = 'KH-0430'

function render() {
  const client = new QueryClient()
  for (const g of portalGraduates()) client.setQueryData(['my-scholarships', g.id], myApplications(g.id))
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <MyApply />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const isDisabled = (html: string, label: string) => {
  const tag = html.match(new RegExp(`<button[^>]*>${label}</button>`))?.[0]
  if (!tag) throw new Error(`No ${label} button rendered`)
  return / disabled=""/.test(tag)
}

beforeEach(() => {
  stubMemoryStorage()
})

afterEach(() => {
  setViewAs(null)
  vi.unstubAllGlobals()
})

describe('MyApply', () => {
  it('keeps every write button disabled while staff preview another graduate', () => {
    setViewAs(null)
    const html = render()
    expect(html).toContain('You are previewing this portal')
    expect(isDisabled(html, 'Start an application')).toBe(true)
  })

  it('lets the graduate who owns the portal change and send a draft', () => {
    const member = teamMemberStore.get('TM-04')
    if (!member) throw new Error('TM-04 missing from the seed')
    teamMemberStore.update('TM-04', member.version, { graduateId: draftOwner })
    setViewAs({ role: 'Graduate', scope: [] })
    const html = render()
    expect(html).not.toContain('You are previewing this portal')
    expect(isDisabled(html, 'Change')).toBe(false)
    expect(isDisabled(html, 'Send')).toBe(false)
  })
})
