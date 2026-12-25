import { currencies, type Currency } from '@/lib/money'
import type { Allocation, BudgetLine, FinancialRecord } from '../api/types'

export interface BudgetTotals {
  currency: Currency
  planned: number
  spent: number
  income: number
}

const sumOf = <T>(rows: readonly T[], amount: (row: T) => number) => rows.reduce((sum, row) => sum + amount(row), 0)

/** Per currency, because amounts in different currencies are never added together. */
export const budgetTotals = (lines: readonly BudgetLine[], records: readonly FinancialRecord[]): BudgetTotals[] =>
  currencies
    .map((currency) => {
      const here = records.filter((r) => r.currency === currency)
      return {
        currency,
        planned: sumOf(lines.filter((l) => l.currency === currency), (l) => l.planned_minor),
        spent: sumOf(here.filter((r) => r.kind === 'EXPENSE'), (r) => r.amount_minor),
        income: sumOf(here.filter((r) => r.kind === 'INCOME'), (r) => r.amount_minor),
      }
    })
    .filter((t) => t.planned > 0 || t.spent > 0 || t.income > 0)

export function spentByLine(records: readonly FinancialRecord[]): ReadonlyMap<string, number> {
  const spent = new Map<string, number>()
  for (const r of records) {
    if (r.kind === 'EXPENSE' && r.budget_line_id) spent.set(r.budget_line_id, (spent.get(r.budget_line_id) ?? 0) + r.amount_minor)
  }
  return spent
}

export interface AllocationTotals {
  currency: Currency
  awaiting: number
  approved: number
  paid: number
  students: number
}

/** A student with two kinds of support is one student. */
const studentsReached = (rows: readonly Allocation[]) => {
  const named = new Set(rows.flatMap(({ recipient: to }) => (to.kind === 'BENEFICIARY' ? [to.merged_into_id ?? to.beneficiary_id] : [])))
  return named.size + sumOf(rows, ({ recipient: to }) => (to.kind === 'SCHOOL' ? (to.recipient_count ?? 0) : 0))
}

/** `approved` is approved and still to be paid, so the three amounts never count one allocation twice. */
export const allocationTotals = (rows: readonly Allocation[]): AllocationTotals[] =>
  currencies
    .map((currency) => {
      const here = rows.filter((a) => a.currency === currency)
      const inStatus = (status: Allocation['status']) => sumOf(here.filter((a) => a.status === status), (a) => a.amount_minor)
      return {
        currency,
        awaiting: inStatus('DRAFT'),
        approved: inStatus('APPROVED'),
        paid: inStatus('DISBURSED'),
        students: studentsReached(here.filter((a) => a.status !== 'DRAFT')),
      }
    })
    .filter((t) => t.awaiting > 0 || t.approved > 0 || t.paid > 0)
