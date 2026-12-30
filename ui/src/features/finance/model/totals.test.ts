import { describe, expect, it } from 'vitest'
import { aLine, anAllocation, aRecord } from '../testRecords'
import { allocationTotals, budgetTotals, spendingOf, spentByLine } from './totals'

describe('totals', () => {
  it('keep currencies apart and income out of spending', () => {
    const lines = [aLine(), aLine({ id: 'line-2', currency: 'USD', planned_minor: 9000 })]
    const records = [
      aRecord(),
      aRecord({ id: 'r2', amount_minor: 50000, budget_line_id: null }),
      aRecord({ id: 'r3', kind: 'INCOME', budget_line_id: null, amount_minor: 700000 }),
      aRecord({ id: 'r4', currency: 'USD', budget_line_id: 'line-2', amount_minor: 1000 }),
    ]
    const spending = spendingOf(records, [])
    expect(budgetTotals(lines, records, spending)).toEqual([
      { currency: 'KES', planned: 500000, spent: 250000, income: 700000 },
      { currency: 'USD', planned: 9000, spent: 1000, income: 0 },
    ])
    expect(Object.fromEntries(spentByLine(spending))).toEqual({ 'line-1': 200000, 'line-2': 1000 })
  })

  it('count an allocation as spent once it is paid, on its own line or on none', () => {
    const allocations = [
      anAllocation({ status: 'DISBURSED', budget_line_id: 'line-1', amount_minor: 30000 }),
      anAllocation({ id: 'a2', status: 'DISBURSED', amount_minor: 4000 }),
      anAllocation({ id: 'a3', status: 'APPROVED', budget_line_id: 'line-1', amount_minor: 500 }),
      anAllocation({ id: 'a4', budget_line_id: 'line-1', amount_minor: 60 }),
    ]
    const spending = spendingOf([aRecord()], allocations)
    expect(budgetTotals([aLine()], [aRecord()], spending)).toEqual([{ currency: 'KES', planned: 500000, spent: 234000, income: 0 }])
    expect(Object.fromEntries(spentByLine(spending))).toEqual({ 'line-1': 230000 })
  })

  it('leave out what came back from a paid allocation', () => {
    const allocations = [
      anAllocation({ status: 'DISBURSED', budget_line_id: 'line-1', amount_minor: 30000, refunded_minor: 12000 }),
      anAllocation({ id: 'a2', status: 'DISBURSED', budget_line_id: 'line-1', amount_minor: 500, refunded_minor: 500 }),
    ]
    const spending = spendingOf([], allocations)
    expect(budgetTotals([], [], spending)).toEqual([{ currency: 'KES', planned: 0, spent: 18000, income: 0 }])
    expect(Object.fromEntries(spentByLine(spending))).toEqual({ 'line-1': 18000 })
    expect(allocationTotals(allocations)).toMatchObject([{ paid: 18000 }])
  })

  it('count an allocation in one step only, and a student once', () => {
    const { recipient } = anAllocation()
    const school = { ...recipient, kind: 'SCHOOL' as const, beneficiary_id: null, school_id: 's1', recipient_count: 40 }
    const rows = [
      anAllocation({ amount_minor: 1 }),
      anAllocation({ id: 'a2', status: 'APPROVED', amount_minor: 20 }),
      anAllocation({ id: 'a3', status: 'DISBURSED', support_kind: 'SUPPORT', amount_minor: 300 }),
      anAllocation({ id: 'a4', status: 'APPROVED', recipient: { ...recipient, beneficiary_id: 'old', merged_into_id: 'student-1' }, amount_minor: 4000 }),
      anAllocation({ id: 'a5', status: 'APPROVED', recipient: school, amount_minor: 50000 }),
    ]
    expect(allocationTotals(rows)).toEqual([{ currency: 'KES', awaiting: 1, approved: 54020, paid: 300, students: 41 }])
  })
})
