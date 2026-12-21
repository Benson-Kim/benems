import { describe, expect, it } from 'vitest'
import { amountText, formatMoney, recordProblem, toMinor } from './eventBudgets'
import { allocationTotals, approvalProblem, type MissionAllocation } from './missionAllocations'

describe('eventBudgets money helpers', () => {
  it('avoids negative zero and non-finite outputs in formatMoney and amountText', () => {
    expect(formatMoney(-0, 'KES')).toBe('KES 0.00')
    expect(formatMoney(Number.NaN, 'USD')).toBe('USD 0.00')
    expect(amountText(-0)).toBe('0.00')
    expect(amountText(Number.POSITIVE_INFINITY)).toBe('0.00')
  })

  it('accepts trailing decimals and rejects negative or malformed strings in toMinor', () => {
    expect(toMinor('1,250.')).toBe(125000)
    expect(toMinor('0.5')).toBe(50)
    expect(toMinor('-10')).toBeNull()
    expect(toMinor('12.345')).toBeNull()
  })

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

describe('missionAllocations totals and four-eyes approval', () => {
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

  it('counts a college student once across multiple approved support kinds in the same currency', () => {
    const rows: MissionAllocation[] = [
      { ...base, id: 'AL-101', supportKind: 'SCHOLARSHIP', amountMinor: 4000000 },
      { ...base, id: 'AL-102', supportKind: 'SUPPORT', amountMinor: 1500000 },
    ]
    const totals = allocationTotals(rows)
    expect(totals).toEqual([{ currency: 'KES', approved: 5500000, awaiting: 0, students: 1 }])
  })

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
