import { describe, expect, it } from 'vitest'
import { canAccessPage, canAccessSection, evaluatePolicy, rolesForAction, rolesForSection, type Action, type Actor } from './permissions'

const admin: Actor = { role: 'System Admin', memberId: 'TM-01', scope: [{ kind: 'ORGANIZATION' }] }
const approver: Actor = { role: 'Scholarship approver', memberId: 'TM-02', scope: [{ kind: 'ORGANIZATION' }] }
const graduate: Actor = { role: 'Graduate', memberId: 'TM-06', scope: [] }
const scopelessCoordinator: Actor = { role: 'Leadership coordinator', memberId: 'TM-03' }

describe('evaluatePolicy (RBAC + ABAC + ReBAC)', () => {
  it('allows an authorized role without blocking context', () => {
    const decision = evaluatePolicy(admin, 'beneficiary.edit')
    expect(decision.allowed).toBe(true)
    expect(decision.policyId).toBe('pol.beneficiary.edit.v2')
  })

  it('denies an unauthorized role with role-denied policyId', () => {
    const decision = evaluatePolicy(graduate, 'beneficiary.edit')
    expect(decision.allowed).toBe(false)
    expect(decision.policyId).toBe('pol.beneficiary.edit.v2:role-denied')
  })

  it('denies when grantExpiresAt is in the past', () => {
    const decision = evaluatePolicy(admin, 'beneficiary.edit', {
      grantExpiresAt: '2020-01-01T00:00:00Z',
    })
    expect(decision.allowed).toBe(false)
    expect(decision.policyId).toBe('pol.beneficiary.edit.v2:grant-expired')
  })

  it('enforces conflict-of-interest recusal for an otherwise authorized approver', () => {
    const decision = evaluatePolicy(approver, 'scholarship.decide', {
      conflictedMemberIds: ['TM-02'],
    })
    expect(decision.allowed).toBe(false)
    expect(decision.policyId).toBe('pol.scholarship.decide.v2:conflict-recusal')
  })

  it('enforces separation of duties against disallowActorIds', () => {
    const decision = evaluatePolicy(admin, 'allocation.approve', {
      disallowActorIds: ['TM-01'],
    })
    expect(decision.allowed).toBe(false)
    expect(decision.policyId).toBe('pol.allocation.approve.v2:separation-of-duties')
  })

  it('fails closed on requiredScope and ownerMemberId when actor.scope is omitted', () => {
    const scoped = evaluatePolicy(scopelessCoordinator, 'beneficiary.edit', {
      requiredScope: { kind: 'EVENT', eventId: 'MT-2027' },
    })
    expect(scoped.allowed).toBe(false)
    expect(scoped.policyId).toBe('pol.beneficiary.edit.v2:out-of-scope')

    const owned = evaluatePolicy(scopelessCoordinator, 'beneficiary.edit', {
      ownerMemberId: 'TM-99',
    })
    expect(owned.allowed).toBe(false)
    expect(owned.policyId).toBe('pol.beneficiary.edit.v2:owner-mismatch')
  })

  it('fails closed on conflict recusal and separation of duties when actor.memberId is omitted', () => {
    const anonApprover: Actor = { role: 'Scholarship approver', scope: [{ kind: 'ORGANIZATION' }] }
    const conflicted = evaluatePolicy(anonApprover, 'scholarship.decide', {
      conflictedMemberIds: ['TM-02'],
    })
    expect(conflicted.allowed).toBe(false)
    expect(conflicted.policyId).toBe('pol.scholarship.decide.v2:conflict-recusal')

    const anonAdmin: Actor = { role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }] }
    const sod = evaluatePolicy(anonAdmin, 'allocation.approve', {
      disallowActorIds: ['TM-01'],
    })
    expect(sod.allowed).toBe(false)
    expect(sod.policyId).toBe('pol.allocation.approve.v2:separation-of-duties')
  })

  it('fails closed on unknown roles for ALL_STAFF sections, unknown actions, and blank scope IDs', () => {
    expect(canAccessSection({ role: 'Unknown Role' }, 'Dashboard')).toBe(false)
    expect(canAccessSection({ role: '' }, 'Settings')).toBe(false)
    expect(rolesForAction('unknown.action' as Action)).toEqual([])
    expect(rolesForAction('constructor' as Action)).toEqual([])
    expect(evaluatePolicy(admin, 'toString' as Action).allowed).toBe(false)
    expect(evaluatePolicy(admin, 'constructor' as Action).policyId).toBe('pol.deny.unknown-action')

    const scopedCoordinator: Actor = {
      role: 'Leadership coordinator',
      memberId: 'TM-03',
      scope: [{ kind: 'EVENT', eventId: '' }],
    }
    const blankScope = evaluatePolicy(scopedCoordinator, 'beneficiary.edit', {
      requiredScope: { kind: 'EVENT', eventId: '   ' },
    })
    expect(blankScope.allowed).toBe(false)
    expect(blankScope.policyId).toBe('pol.beneficiary.edit.v2:out-of-scope')
  })

  it('normalizes percent-encoded, uppercase, and trailing-slash paths in canAccessPage', () => {
    const contentEditor: Actor = { role: 'Content editor', memberId: 'TM-08', scope: [{ kind: 'ORGANIZATION' }] }
    expect(canAccessPage(contentEditor, 'Reports', '/reports')).toBe(true)
    expect(canAccessPage(contentEditor, 'Reports', '/exports')).toBe(false)
    expect(canAccessPage(contentEditor, 'Reports', '/EXPORTS/')).toBe(false)
    expect(canAccessPage(contentEditor, 'Reports', '/%65xports')).toBe(false)
    expect(canAccessPage(contentEditor, 'Reports', '/exports/EXP-1')).toBe(false)
  })

  it('opens scholarships to the roles the server lets view them, and to no other education role', () => {
    const viewers = ['System Admin', 'Leadership coordinator', 'Records steward', 'Scholarship coordinator', 'Scholarship reviewer', 'Scholarship approver']
    expect([...rolesForAction('scholarship.view')].sort()).toEqual([...viewers].sort())
    const opens = (role: string) => canAccessPage({ role, memberId: 'TM-08', scope: [{ kind: 'ORGANIZATION' }] }, 'Education', '/scholarships/')
    expect(viewers.every(opens)).toBe(true)
    expect(canAccessSection({ role: 'School liaison' }, 'Education')).toBe(true)
    expect(opens('School liaison')).toBe(false)
  })

  it('keeps canAccessPage in lockstep with action-gated <RequireRole> routes across family and education paths', () => {
    const reviewer: Actor = { role: 'Scholarship reviewer', memberId: 'TM-09', scope: [{ kind: 'ORGANIZATION' }] }
    const liaison: Actor = { role: 'School liaison', memberId: 'TM-10', scope: [{ kind: 'ORGANIZATION' }] }
    const steward: Actor = { role: 'Records steward', memberId: 'TM-11', scope: [{ kind: 'ORGANIZATION' }] }

    // Reviewer can view Beneficiaries & Education, but cannot add notes, edit records, or upload report cards.
    expect(canAccessPage(reviewer, 'Beneficiaries', '/beneficiaries')).toBe(true)
    expect(canAccessPage(reviewer, 'Beneficiaries', '/family/note')).toBe(false)
    expect(canAccessPage(reviewer, 'Beneficiaries', '/family/member-note/')).toBe(false)
    expect(canAccessPage(reviewer, 'Beneficiaries', '/family/member/new')).toBe(false)
    expect(canAccessPage(reviewer, 'Beneficiaries', '/family/member/edit')).toBe(false)
    expect(canAccessPage(reviewer, 'Education', '/education/REC-1')).toBe(true)
    expect(canAccessPage(reviewer, 'Education', '/education/REC%2F1/edit/')).toBe(false)
    expect(canAccessPage(reviewer, 'Education', '/education/REC-1/upload-report-card')).toBe(false)
    expect(canAccessPage(reviewer, 'Education', '/education/REC-1/observations/new')).toBe(false)

    // School liaison can upload report cards & observations, but cannot edit academic records.
    expect(canAccessPage(liaison, 'Education', '/education/REC-1/upload-report-card')).toBe(true)
    expect(canAccessPage(liaison, 'Education', '/education/REC-1/observations/new')).toBe(true)
    expect(canAccessPage(liaison, 'Education', '/education/REC-1/EDIT')).toBe(false)

    // Records steward is allowed across all of them.
    expect(canAccessPage(steward, 'Beneficiaries', '/family/note')).toBe(true)
    expect(canAccessPage(steward, 'Beneficiaries', '/family/member/new')).toBe(true)
    expect(canAccessPage(steward, 'Education', '/education/REC-1/edit')).toBe(true)
    expect(canAccessPage(steward, 'Education', '/education/REC-1/upload-report-card')).toBe(true)
  })

  it('keeps rolesForSection in lockstep with canAccessSection and fails closed on unknown sections', () => {
    expect(rolesForSection('Unknown Section')).toEqual([])
    expect(rolesForSection('Dashboard')).not.toContain('Graduate')
    expect(rolesForSection('Dashboard')).not.toContain('School representative')
    expect(rolesForSection('Dashboard')).toContain('Leadership coordinator')
    expect(rolesForSection('Beneficiaries')).toContain('Records steward')
    expect(rolesForSection('My portal')).toContain('Graduate')
    expect(rolesForSection('Settings')).toContain('Graduate')
    expect(rolesForSection('Settings')).toContain('School representative')
  })
})

describe('permissions deny on safeguarding, expiry and ownership', () => {
  const now = new Date('2026-12-23T12:00:00Z')
  const focal: Actor = { role: 'Safeguarding focal point', memberId: 'TM-09', scope: [{ kind: 'ORGANIZATION' }] }

  it('gives System Admin no implicit safeguarding access', () => {
    const denied = evaluatePolicy(admin, 'beneficiary.supportCase', { sensitivity: 'safeguarding' })
    expect(denied.allowed).toBe(false)
    expect(denied.policyId).toBe('pol.beneficiary.supportCase.v2:safeguarding-denied')
    expect(evaluatePolicy(admin, 'beneficiary.supportCase', { sensitivity: 'safeguarding', hasSafeguardingGrant: true }).allowed).toBe(true)
    expect(evaluatePolicy(focal, 'beneficiary.supportCase', { sensitivity: 'safeguarding' }).allowed).toBe(true)
  })

  it('denies when actor.grantExpiresAt is expired or invalid, in policy, sections and pages', () => {
    for (const grantExpiresAt of ['2026-12-23T11:59:59Z', 'not a date', '']) {
      const expired: Actor = { ...admin, grantExpiresAt }
      const decision = evaluatePolicy(expired, 'beneficiary.edit', { now })
      expect(decision.allowed).toBe(false)
      expect(decision.policyId).toBe('pol.beneficiary.edit.v2:grant-expired')
      expect(canAccessSection(expired, 'Dashboard')).toBe(false)
      expect(canAccessPage(expired, 'Beneficiaries', '/beneficiaries')).toBe(false)
    }
    const live: Actor = { ...admin, grantExpiresAt: '2099-01-01T00:00:00Z' }
    expect(evaluatePolicy(live, 'beneficiary.edit', { now }).allowed).toBe(true)
    expect(canAccessSection(live, 'Dashboard')).toBe(true)
    expect(canAccessSection({ ...admin, grantExpiresAt: null }, 'Dashboard')).toBe(true)
  })

  it('binds self-service actions to the owner, even for organization-scoped staff', () => {
    const actions: Action[] = [
      'portal.survey.submit',
      'portal.transcript.upload',
      'portal.message.manage',
      'portal.application.manage',
    ]
    for (const action of actions) {
      expect(evaluatePolicy(graduate, action, { ownerMemberId: 'TM-06' }).allowed).toBe(true)
      expect(evaluatePolicy(graduate, action, { ownerMemberId: 'TM-07' }).policyId).toMatch(/:owner-mismatch$/)
      expect(evaluatePolicy(graduate, action).allowed).toBe(false)
      expect(evaluatePolicy(admin, action, { ownerMemberId: 'TM-06' }).allowed).toBe(false)
      expect(evaluatePolicy({ role: 'Records steward', memberId: 'TM-06', scope: [] }, action, { ownerMemberId: 'TM-06' }).policyId).toMatch(
        /:role-denied$/,
      )
      expect(rolesForAction(action)).toEqual([
        'Graduate',
        'Selected graduate facilitator',
        'System Admin',
        'Leadership coordinator',
        'Scholarship coordinator',
      ])
    }
  })
})

