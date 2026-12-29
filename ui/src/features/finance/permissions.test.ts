import { describe, expect, it } from 'vitest'
import { can, canAccessPage, type Action } from '@/lib/permissions'
import { eventContext } from '@/lib/authContext'
import type { DutyScope } from '@/lib/missionTypes'
import serverPolicy from '../../../../api/apps/identity/domain/policy.py?raw'

const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const event: DutyScope[] = [{ kind: 'EVENT', eventId: 'event-1' }]
const pools = ['finance.pool.view', 'finance.pool.manage', 'finance.pool.withdrawRequest', 'finance.pool.withdrawApprove'] as const satisfies readonly Action[]
const ledger = ['finance.ledger.view', 'finance.ledger.keep', 'finance.ledger.approve'] as const satisfies readonly Action[]
const events = ['finance.view', 'allocation.edit', 'allocation.disburse', 'allocation.approve', 'budget.edit'] as const satisfies readonly Action[]

describe('who may touch money', () => {
  it.each([...pools, ...ledger, ...events])('the server has a rule for %s too', (action) => {
    expect(serverPolicy).toContain(`"${action}"`)
  })

  it('keeps fund pools to the two roles that hold them, across the whole organization', () => {
    for (const action of pools) {
      expect(can({ role: 'Leadership coordinator', scope: org }, action)).toBe(true)
      expect(can({ role: 'Leadership coordinator', scope: event }, action)).toBe(false)
      expect(can({ role: 'Mission coordinator', scope: org }, action)).toBe(false)
    }
    expect(canAccessPage({ role: 'Mission coordinator', scope: org }, 'Events', '/fund-pools')).toBe(false)
  })

  it('shares the ledger between the person who prepares and the one who approves', () => {
    const allowed = (role: string) => ledger.filter((action) => can({ role, scope: org }, action))
    expect(allowed('Finance officer')).toEqual(['finance.ledger.view', 'finance.ledger.keep'])
    expect(allowed('Finance approver')).toEqual(['finance.ledger.view', 'finance.ledger.approve'])
    expect(allowed('Leadership coordinator')).toEqual([...ledger])
    expect(allowed('US board liaison')).toEqual(['finance.ledger.view'])
    expect(allowed('System Admin')).toEqual([])
    expect(can({ role: 'Finance officer', scope: event }, 'finance.ledger.view')).toBe(false)
  })

  it('lets the people who draft see the money, but not pay it', () => {
    const context = eventContext('event-1')
    const coordinator = { role: 'Mission coordinator', scope: event }
    expect(can(coordinator, 'finance.view', context)).toBe(true)
    expect(can(coordinator, 'allocation.disburse', context)).toBe(false)
    expect(can(coordinator, 'finance.view', eventContext('event-2'))).toBe(false)
  })
})
