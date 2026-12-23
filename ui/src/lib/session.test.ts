import { afterEach, describe, expect, it } from 'vitest'
import { getSignedInUserSnapshot, sessionIdentityKey, setViewAs } from './session'

describe('session view-as management', () => {
  afterEach(() => {
    setViewAs(null)
  })

  it('updates and clears the active view-as role and scope cleanly', () => {
    const baseline = getSignedInUserSnapshot()
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    const switched = getSignedInUserSnapshot()
    expect(switched.role).toBe('Records steward')
    expect(switched.scope).toEqual([{ kind: 'ORGANIZATION' }])

    setViewAs(null)
    expect(getSignedInUserSnapshot().role).toBe(baseline.role)
  })

  it('rejects unknown roles in setViewAs and falls back to System Admin', () => {
    setViewAs({ role: 'Not A Real Role', scope: [{ kind: 'ORGANIZATION' }] })
    expect(getSignedInUserSnapshot().role).toBe('System Admin')
  })

  it('changes sessionIdentityKey when scope changes under the same role and avoids delimiter collisions', () => {
    setViewAs({ role: 'School liaison', scope: [{ kind: 'SCHOOL', schoolName: 'Alliance High' }] })
    const first = sessionIdentityKey(getSignedInUserSnapshot())
    setViewAs({ role: 'School liaison', scope: [{ kind: 'SCHOOL', schoolName: 'Kenya High' }] })
    const second = sessionIdentityKey(getSignedInUserSnapshot())
    expect(first).not.toBe(second)

    const a = sessionIdentityKey({ memberId: 'M1', role: 'School liaison', scope: [{ kind: 'SCHOOL', schoolName: 'A,SCHOOL:B' }] })
    const b = sessionIdentityKey({
      memberId: 'M1',
      role: 'School liaison',
      scope: [{ kind: 'SCHOOL', schoolName: 'A' }, { kind: 'SCHOOL', schoolName: 'B' }],
    })
    expect(a).not.toBe(b)
  })
})
