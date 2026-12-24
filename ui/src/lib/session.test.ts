import { afterEach, describe, expect, it, vi } from 'vitest'
import { UserFacingError } from './errors'
import { can, canAccessSection } from './permissions'
import {
  getSignedInUserSnapshot,
  sessionIdentityKey,
  setViewAs,
  signInSession,
  signOutSession,
  signedInUser,
} from './session'
import { stubMemoryStorage } from './testStorage'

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

describe('sign-out and sign-in', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
    setViewAs(null)
  })

  it('signs in an account with no team member record under its account id, and carries the enrolment flags', () => {
    stubMemoryStorage({})
    signInSession({ memberId: '', accountId: 'acct-1', name: 'New Person', initials: 'NP', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], mustEnrollMfa: true, requiresPasskey: true, hasSafeguardingGrant: true })
    expect(getSignedInUserSnapshot()).toMatchObject({ memberId: 'acct-1', accountId: 'acct-1', mustEnrollMfa: true, requiresPasskey: true, hasSafeguardingGrant: true })
  })

  it('gives an account that must still enrol a different identity key, so its records reload once it has', () => {
    const user = { memberId: 'TM-1', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' as const }], authenticated: true }
    expect(sessionIdentityKey({ ...user, mustEnrollMfa: true })).not.toBe(sessionIdentityKey({ ...user, mustEnrollMfa: false }))
  })

  it('starts authenticated in tests with no grant expiry', () => {
    const snap = getSignedInUserSnapshot()
    expect(snap.authenticated).toBe(true)
    expect(snap.grantExpiresAt).toBeNull()
  })

  it('signOutSession clears identity, role, scope and grant and never falls back to System Admin', () => {
    const storage = stubMemoryStorage({ 'benems.mock.viewAs': '{"role":"System Admin","scope":[{"kind":"ORGANIZATION"}]}' })
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    signOutSession()
    const snap = getSignedInUserSnapshot()
    expect(snap).toMatchObject({ authStatus: 'unauthenticated', authenticated: false, memberId: '', name: '', initials: '', role: '', scope: [], grantExpiresAt: null })
    expect(signedInUser.role).toBe('')
    expect(signedInUser.authenticated).toBe(false)
    expect(storage.get('benems.mock.viewAs')).toBe('{"authenticated":false}')
    expect(canAccessSection(signedInUser, 'Dashboard')).toBe(false)
    expect(can(signedInUser, 'beneficiary.edit')).toBe(false)
    expect(can(signedInUser, 'settings.reset')).toBe(false)
  })

  it('signInSession starts a validated session with a grant expiry and rejects unknown roles', () => {
    signOutSession()
    signInSession({
      memberId: ' TM-02 ',
      name: 'Test Steward',
      initials: 'TS',
      role: 'Records steward',
      scope: [{ kind: 'SCHOOL', schoolName: ' Kaaga Boys ' }],
      grantExpiresAt: '2099-01-01T00:00:00Z',
    })
    const snap = getSignedInUserSnapshot()
    expect(snap).toMatchObject({ authenticated: true, memberId: 'TM-02', role: 'Records steward', grantExpiresAt: '2099-01-01T00:00:00Z' })
    expect(snap.scope).toEqual([{ kind: 'SCHOOL', schoolName: 'Kaaga Boys' }])

    expect(() => signInSession({ memberId: 'X', name: 'X', initials: 'X', role: 'Root', scope: [] })).toThrow(UserFacingError)
    expect(() =>
      signInSession({ memberId: 'X', name: 'X', initials: 'X', role: 'Graduate', scope: [{ kind: 'ORGANIZATION' }] }),
    ).toThrow(UserFacingError)
  })

  it('denies everything once the session grant has expired', () => {
    signInSession({ memberId: 'TM-01', name: 'A', initials: 'A', role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: '2020-01-01T00:00:00Z' })
    expect(can(signedInUser, 'beneficiary.edit')).toBe(false)
    expect(canAccessSection(signedInUser, 'Dashboard')).toBe(false)
  })

  it('refuses setViewAs outside development and tests', () => {
    vi.stubEnv('DEV', false)
    vi.stubEnv('MODE', 'production')
    expect(() => setViewAs({ role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] })).toThrow(UserFacingError)
  })
})
