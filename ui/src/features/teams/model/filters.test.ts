import { describe, expect, it } from 'vitest'
import { dutyFilters, MAX_SEARCH, memberFilters, taskFilters, teamViewLink, teamViewOf } from './filters'

const link = (text: string) => new URLSearchParams(text)

describe('filters in the link', () => {
  it('fall back to the default when they cannot be read', () => {
    expect(memberFilters.read(link('status=Retired&role=Boss&sort=age&archived=yes'))).toEqual({
      search: '',
      status: '',
      role: '',
      sort: 'name',
      archived: false,
    })
    expect(dutyFilters.read(link('duty=NOPE&scope=EVENT&period=NOPE'))).toEqual({ duty: '', scope: 'EVENT', period: '' })
    expect(taskFilters.read(link('owner=../../me&show=OVERDUE&mine=1'))).toMatchObject({ owner: '', show: 'OVERDUE', mine: true })
    expect(memberFilters.read(link(`search=${'a'.repeat(500)}`)).search).toHaveLength(MAX_SEARCH)
  })

  it('come back the same after being written, leaving defaults out and the tab in place', () => {
    const written = taskFilters.write(link('view=tasks'), { show: 'BLOCKED', mine: true, search: 'bus & hall' })
    expect(taskFilters.read(link(written.toString()))).toMatchObject({ show: 'BLOCKED', mine: true, search: 'bus & hall', sort: '-created_at' })
    expect(written.get('view')).toBe('tasks')
    expect(written.has('sort')).toBe(false)
    expect(taskFilters.write(written, { show: '', mine: false, search: '' }).toString()).toBe('view=tasks')
  })

  it('open the members first, and any tab afresh', () => {
    expect(teamViewOf(link(''))).toBe('members')
    expect(teamViewOf(link('view=elsewhere'))).toBe('members')
    expect(teamViewOf(teamViewLink('duties'))).toBe('duties')
    expect(teamViewLink('tasks').toString()).toBe('view=tasks')
  })
})
