import { describe, expect, it } from 'vitest'
import { overlapOf, rebased } from '@/lib/records/drafts'
import type { LinkInput, OwnWorkspace, WorkspaceInput } from '../api/types'
import { clashesWith, clockOf, entriesOf, instantOf, monthAfter, periodOf, visitChanges, visitDraftOf, visitWords } from './calendar'
import { accessFor, hrefOf } from './choosing'
import { linkProblem, memberProblem, slugOf, windowProblem, workspaceProblem } from './validation'

const seat = (change: Partial<OwnWorkspace> = {}): OwnWorkspace => ({
  grant_id: 'g-1', role: 'Committee member', workspace_id: 'w-1', code: 'AUDIT', slug: 'audit', name: 'Audit', governance_kind: 'board', is_safeguarding_compartment: false, office: 'member', voting_member: true, is_guest: false, valid_until: null, archived_at: null, ...change,
})

describe('which access opens a committee', () => {
  it('is the one in use when that already opens it, and otherwise a seat before mere clearance', () => {
    const cleared = seat({ grant_id: 'g-2', office: null })
    expect(accessFor([cleared, seat()], 'audit', null)?.grant_id).toBe('g-1')
    expect(accessFor([cleared, seat()], 'audit', 'g-2')?.grant_id).toBe('g-2')
    expect(accessFor([cleared], 'audit', 'g-9')?.grant_id).toBe('g-2')
  })

  it('is the one picked from the list, as long as it opens that committee', () => {
    const both = [seat(), seat({ grant_id: 'g-2', office: null })]
    expect(accessFor(both, 'audit', 'g-1', 'g-2')?.grant_id).toBe('g-2')
    expect(accessFor(both, 'audit', 'g-1', 'g-9')?.grant_id).toBe('g-1')
  })

  it('is none for another committee or for a guest', () => {
    expect(accessFor([seat()], 'schools', 'g-1')).toBeNull()
    expect(accessFor([seat({ is_guest: true, office: null })], 'audit', 'g-1')).toBeNull()
  })

  it('is written safely in the address', () => {
    expect(hrefOf('a/b', 'motions')).toBe('/w/a%2Fb/motions')
  })
})

describe('the calendar', () => {
  it('works in the organization’s time and rolls over the year', () => {
    expect(instantOf('2026-05-04', '09:30')).toBe('2026-05-04T09:30:00+03:00')
    expect(instantOf('', '09:30')).toBe('')
    expect([monthAfter('2026-12', 1), monthAfter('2026-01', -1)]).toEqual(['2027-01', '2025-12'])
    expect(periodOf('2026-12').ends_at).toBe('2027-01-01T00:00:00+03:00')
  })

  it('lists other committees’ times without a name among one’s own', () => {
    const visit = { id: 'v', version: 1, workspace_id: 'w-1', school_id: 's', title: 'Visit', note: '', starts_at: '2026-05-04T09:00:00Z', ends_at: '2026-05-04T10:00:00Z', state: 'planned' as const }
    const entries = entriesOf({ items: [visit], busy: [{ starts_at: '2026-05-03T09:00:00Z', ends_at: '2026-05-03T10:00:00Z' }] })
    expect(entries.map((one) => one.visit?.title ?? null)).toEqual([null, 'Visit'])
  })
  it('says what else the school has at that time, but not the visit being moved or one called off', () => {
    const at = (from: string, to: string) => ({ starts_at: instantOf('2026-05-04', from), ends_at: instantOf('2026-05-04', to) })
    const visit = { id: 'v', version: 1, workspace_id: 'w-1', school_id: 's', title: 'Visit', note: '', ...at('09:00', '12:00'), state: 'planned' as const }
    const calendar = { items: [visit, { ...visit, id: 'x', state: 'cancelled' as const }], busy: [at('11:00', '13:00')] }
    expect(clashesWith(at('10:00', '11:30'), calendar).map((one) => one.key)).toEqual(['v', expect.stringContaining('busy')])
    expect(clashesWith(at('09:30', '10:00'), calendar, 'v')).toEqual([])
    expect(clashesWith(at('13:00', '14:00'), calendar)).toEqual([])
  })
  it('reads a moment on the organization’s clock', () => {
    expect(clockOf(instantOf('2026-05-04', '01:30'))).toEqual({ day: '2026-05-04', time: '01:30' })
  })
})

describe('what is checked before it is sent', () => {
  const place: WorkspaceInput = {
    code: 'AUDIT-1', slug: 'audit-1', name: 'Audit', governance_kind: 'board', parent_workspace_id: null, charter_summary: '', quorum_count: 2, requires_dual_control_finance: true, is_safeguarding_compartment: false, mandate_valid_until: null,
  }
  it.each([
    [{}, null],
    [{ name: ' ' }, 'name'],
    [{ code: '1A' }, 'code'],
    [{ slug: 'Audit' }, 'address'],
    [{ quorum_count: 1 }, 'vote'],
    [{ governance_kind: 'working_group' as const }, 'belongs'],
    [{ governance_kind: 'working_group' as const, parent_workspace_id: 'w-1' }, 'mandate'],
  ])('a committee with %o', (change, about) => {
    const problem = workspaceProblem({ ...place, ...change })
    if (about === null) expect(problem).toBeNull()
    else expect(problem).toContain(about)
  })

  it('suggests an address from the name', () => {
    expect(slugOf('  Élèves & Schools — 2026! ')).toBe('eleves-schools-2026')
  })

  it('needs a whole account id, a day in order and at most 180 days', () => {
    expect(memberProblem({ user_id: 'amina', office: 'member', valid_until: null, note: '' })).toContain('account id')
    expect(windowProblem({ workspace_id: 'w', title: 'Visit', note: '', starts_at: instantOf('2026-05-04', '12:00'), ends_at: instantOf('2026-05-04', '09:00') })).toContain('end after')
    const link: LinkInput = { source_committee_id: 'w', target_code: 'AUDIT', link_type: 'resource', resource_type: 'committee_motion', resource_id: 'm', purpose: 'Planning', days: 180 }
    expect(linkProblem(link)).toBeNull()
    for (const days of [0, 181, Number.NaN]) expect(linkProblem({ ...link, days })).toContain('180')
  })
})

describe('a visit being changed', () => {
  const visit = { id: 'v', version: 4, workspace_id: 'w-1', school_id: 's', title: 'Visit', note: '', starts_at: '2026-05-04T06:00:00Z', ends_at: '2026-05-06T09:00:00Z', state: 'planned' as const }
  const base = visitDraftOf(visit)

  it('sends only what was changed, so an end on another day stays when no time was touched', () => {
    expect(visitChanges(base, { ...base, title: ' Clinic day ' })).toEqual({ title: 'Clinic day' })
    expect(visitChanges(base, { ...base, note: 'Bring books' })).toEqual({ note: 'Bring books' })
    expect(visitChanges(base, { ...base })).toEqual({})
  })

  it('sends the day and both times together', () => {
    expect(visitChanges(base, { ...base, to: '15:00' })).toEqual({ starts_at: instantOf('2026-05-04', '09:00'), ends_at: instantOf('2026-05-04', '15:00') })
  })

  it('keeps what was typed when somebody else moved it, and never mixes two people’s times', () => {
    const mine = { ...base, title: 'Clinic day', to: '15:00' }
    const theirs = visitDraftOf({ ...visit, version: 5, note: 'Bring books', starts_at: '2026-05-11T06:00:00Z', ends_at: '2026-05-11T09:00:00Z' })
    expect(overlapOf(base, mine, theirs, visitWords)).toEqual({ theirs: ['Note', 'Day'], both: [{ label: 'Day', now: '11 May 2026' }] })
    expect(rebased(base, mine, theirs, visitWords.pairs)).toEqual({ ...mine, note: 'Bring books' })
  })
})
