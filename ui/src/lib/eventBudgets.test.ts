import { describe, expect, it } from 'vitest'
import { recordProblem } from './eventBudgets'
import { approvalProblem, type MissionAllocation } from './missionAllocations'

describe('event budget rules', () => {
  it('rejects future payment dates in recordProblem', () => {
    const problem = recordProblem('EV-HAR-2027', {
      kind: 'EXPENSE',
      lineId: null,
      description: 'Future deposit',
      counterparty: 'Test Vendor',
      reference: 'FUT-9999',
      currency: 'KES',
      amountMinor: 10000,
      occurredOn: '2999-01-01',
    })
    expect(problem).toBe('Payment date cannot be in the future.')
  })
})

describe('four-eyes approval', () => {
  const base: Omit<MissionAllocation, 'id' | 'supportKind' | 'amountMinor'> = {
    version: 1,
    archivedAt: null,
    eventId: 'MT-2027',
    recipientKind: 'BENEFICIARY',
    beneficiaryId: 'BEN-2022-000201',
    schoolName: null,
    need: null,
    count: null,
    description: 'College support',
    currency: 'KES',
    draftedBy: ['Daniel Otieno'],
    approval: { by: 'Esther Mwangi', at: '2026-11-03T10:00:00Z' },
    withdrawal: null,
  }

  it('blocks a drafter from approving their own allocation', () => {
    const draft: MissionAllocation = {
      ...base,
      id: 'AL-103',
      supportKind: 'SCHOLARSHIP',
      amountMinor: 1000000,
      approval: null,
    }
    expect(
      approvalProblem(draft, { name: 'Daniel Otieno', role: 'Mission Coordinator', memberId: 'M-1' }),
    ).toBe('You drafted or changed this allocation, so someone else must approve it.')
  })
})
