import { describe, expect, it } from 'vitest'
import { can, canAccessPage, type Action } from '@/lib/permissions'
import { eventContext } from '@/lib/authContext'
import type { DutyScope } from '@/lib/missionTypes'
import { roleNames } from '@/lib/roleDefinitions'
import serverPolicy from '../../../../api/apps/identity/domain/policy.py?raw'
import serverRoleNames from '../../../../api/apps/identity/domain/roles.py?raw'

const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const event: DutyScope[] = [{ kind: 'EVENT', eventId: 'event-1' }]
const pools = ['finance.pool.view', 'finance.pool.manage', 'finance.pool.withdrawRequest', 'finance.pool.withdrawApprove'] as const satisfies readonly Action[]
const budgets = ['finance.budget.view', 'finance.budget.keep', 'finance.budget.approve'] as const satisfies readonly Action[]
const ledger = ['finance.ledger.view', 'finance.ledger.keep', 'finance.ledger.approve'] as const satisfies readonly Action[]
const events = ['finance.view', 'allocation.edit', 'allocation.disburse', 'allocation.approve', 'budget.edit'] as const satisfies readonly Action[]

/** The roles a rule of the server names, in the words the site uses. */
const serverRoles = (action: string) => {
  const member = new RegExp(`(\\w+) = "${action}"`).exec(serverPolicy)?.[1]
  const rule = new RegExp(`Action\\.${member}: _rule\\(([\\s\\S]*?)\\n    \\),`).exec(serverPolicy)?.[1] ?? ''
  const groups = [...rule.matchAll(/\*(_\w+)/g)].map(([, name]) => new RegExp(`^${name}\\b[^=]*= \\(([^)]*)\\)`, 'm').exec(serverPolicy)?.[1] ?? '')
  const members = [...[rule, ...groups].join(' ').matchAll(/\bR\.(\w+)/g)].map(([, name]) => name)
  return members.map((name) => new RegExp(`^    ${name} = "(.+)"`, 'm').exec(serverRoleNames)?.[1]).sort()
}

describe('who may touch money', () => {
  it.each([...pools, ...budgets, ...ledger])('the server gives %s to the same roles', (action) => {
    const here = roleNames.filter((role) => can({ role, scope: org }, action)).sort()
    expect(here.length).toBeGreaterThan(0)
    expect(serverRoles(action)).toEqual(here)
  })

  it.each([...pools, ...budgets, ...ledger, ...events])('the server has a rule for %s too', (action) => {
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

  it('lets seats on a committee handle its budgets, and the keepers of the funds only read them', () => {
    const allowed = (role: string) => budgets.map((action) => can({ role, scope: org }, action))
    expect(allowed('Committee member')).toEqual([true, true, true])
    expect(allowed('Finance officer')).toEqual([true, true, false])
    expect(allowed('Finance approver')).toEqual([true, false, true])
    expect(allowed('Committee observer')).toEqual([true, false, false])
    expect(allowed('Leadership coordinator')).toEqual([true, false, false])
    expect(allowed('External guest')).toEqual([false, false, false])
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
