import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { AccessForm, AccessReplacedNotice } from './AccessSwitcher'
import { setViewAs, signInSession, type ClientGrant } from '@/lib/session'

const place = { scopeId: null, scope: [], parentEventRef: '', includeDescendants: false, hasSafeguardingGrant: false, expiresAt: null }
const steward: ClientGrant = { ...place, id: 'G-1', role: 'Records steward', scopeType: 'ORGANIZATION', scopeRef: '' }
const liaison: ClientGrant = { ...place, id: 'G-2', role: 'School liaison', scopeType: 'SCHOOL', scopeRef: 'Moi Girls', hasSafeguardingGrant: true, expiresAt: '2027-03-01T09:00:00Z' }

afterEach(() => setViewAs(null))

describe('AccessForm', () => {
  const html = renderToStaticMarkup(<AccessForm choices={[steward, liaison]} activeId="G-1" onCancel={vi.fn()} choose={vi.fn()} onChosen={vi.fn()} />)

  it('tells the choices apart by role, place, safeguarding and end date', () => {
    expect(html).toContain('Records steward')
    expect(html).toContain('Whole organization')
    expect(html).toContain('School: Moi Girls')
    expect(html.match(/Includes safeguarding records/g)).toHaveLength(1)
    expect(html.match(/Until /g)).toHaveLength(1)
  })

  it('starts on the access in use, which cannot be switched to', () => {
    expect(html).toMatch(/<input type="radio"[^>]*checked=""[^>]*value="G-1"|<input type="radio"[^>]*value="G-1"[^>]*checked=""/)
    expect(html.match(/In use/g)).toHaveLength(1)
    expect(html).toMatch(/<button type="submit"[^>]*disabled=""/)
  })

  it('warns that unsaved work is lost', () => {
    expect(html).toContain('not saved is lost')
  })
})

describe('AccessReplacedNotice', () => {
  const start = (accessReplaced: boolean) =>
    signInSession({ memberId: 'TM-1', name: 'Amina', initials: 'A', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], activeGrantId: 'G-1', grants: [steward], accessReplaced })

  it('names the access the session moved to, and is silent otherwise', () => {
    start(true)
    expect(renderToStaticMarkup(<AccessReplacedNotice />)).toContain('You are now working as Records steward (Whole organization).')
    start(false)
    expect(renderToStaticMarkup(<AccessReplacedNotice />)).toBe('')
  })
})
