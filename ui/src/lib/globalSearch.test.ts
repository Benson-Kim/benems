import { describe, expect, it } from 'vitest'
import { beneficiariesInSearchScope } from './globalSearch'
import { canAccessSection, type Actor } from './permissions'

const records = [
  { id: 'B-1', school: 'Kaaga Boys', archivedAt: null },
  { id: 'B-2', school: 'Kaaga Girls', archivedAt: null },
  { id: 'B-3', school: 'Kaaga Boys', archivedAt: '2026-01-01T00:00:00Z' },
]

describe('global search beneficiary scope', () => {
  it('lets roles without the Schools section find beneficiaries in their school scope', () => {
    for (const role of ['Mentor or survey coordinator', 'Safeguarding focal point']) {
      const actor: Actor = { role, memberId: 'TM-10', scope: [{ kind: 'SCHOOL', schoolName: 'Kaaga Boys' }] }
      expect(canAccessSection(actor, 'Schools')).toBe(false)
      expect(beneficiariesInSearchScope(actor, records).map((b) => b.id)).toEqual(['B-1'])
    }
  })

  it('shows organization scope every active record and fails closed otherwise', () => {
    const org: Actor = { role: 'Mentor or survey coordinator', scope: [{ kind: 'ORGANIZATION' }] }
    expect(beneficiariesInSearchScope(org, records).map((b) => b.id)).toEqual(['B-1', 'B-2'])
    expect(beneficiariesInSearchScope({ role: 'Mentor or survey coordinator', scope: [] }, records)).toEqual([])
    expect(beneficiariesInSearchScope({ role: 'Event coordinator', scope: [{ kind: 'ORGANIZATION' }] }, records)).toEqual([])
  })
})
