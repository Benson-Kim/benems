import { describe, expect, it } from 'vitest'
import { kindsForRole, placeForRole, type ScopeChoice } from './accessAdmin'

const nothingYet: ScopeChoice = { kind: 'EVENT', scopeId: null, includeDescendants: false }

describe('the place a role is given for', () => {
  it.each([
    ['Graduate', 'GRADUATE'],
    ['School representative', 'SCHOOL'],
    ['Committee member', 'COMMITTEE'],
    ['Donor partner', 'DONOR_PARTNER'],
    ['Event coordinator', 'EVENT'],
  ])('starts with the usual one for %s', (role, kind) => {
    expect(placeForRole(role, nothingYet).kind).toBe(kind)
  })

  it('never suggests the whole organization, but keeps it when somebody chose it', () => {
    expect(placeForRole('System Admin', nothingYet).kind).toBe('EVENT')
    const everything: ScopeChoice = { kind: 'ORGANIZATION', scopeId: null, includeDescendants: false }
    expect(placeForRole('Records steward', everything)).toBe(everything)
    expect(placeForRole('External guest', everything).kind).toBe('COMMITTEE')
  })

  it('keeps a place that was picked, unless the role cannot have it', () => {
    const school: ScopeChoice = { kind: 'SCHOOL', scopeId: 's-1', includeDescendants: false }
    expect(placeForRole('Records steward', school)).toBe(school)
    expect(placeForRole('Donor partner', school)).toMatchObject({ kind: 'DONOR_PARTNER', scopeId: null })
    expect(kindsForRole('Donor partner')).toEqual(['DONOR_PARTNER'])
  })
})
