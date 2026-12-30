import { currencies, type Currency } from '@/lib/money'
import type { Allocation, BudgetLine, FinancialRecord } from '../api/types'

export interface BudgetTotals {
  currency: Currency
  planned: number
  spent: number
  income: number
}

const sumOf = <T>(rows: readonly T[], amount: (row: T) => number) => rows.reduce((sum, row) => sum + amount(row), 0)

const keptOf = (a: Allocation) => a.amount_minor - a.refunded_minor

/** Money that has left and not come back: expenses, and allocations once paid, which have no expense of their own. */
export const spendingOf = (records: readonly FinancialRecord[], allocations: readonly Allocation[]) => [
  ...records.filter((r) => r.kind === 'EXPENSE'),
  ...allocations.filter((a) => a.status === 'DISBURSED').map((a) => ({ ...a, amount_minor: keptOf(a) })),
]

type Spending = ReturnType<typeof spendingOf>

/** Per currency, because amounts in different currencies are never added together. */
export const budgetTotals = (lines: readonly BudgetLine[], records: readonly FinancialRecord[], spending: Spending): BudgetTotals[] =>
  currencies
    .map((currency) => ({
      currency,
      planned: sumOf(lines.filter((l) => l.currency === currency), (l) => l.planned_minor),
      spent: sumOf(spending.filter((s) => s.currency === currency), (s) => s.amount_minor),
      income: sumOf(records.filter((r) => r.kind === 'INCOME' && r.currency === currency), (r) => r.amount_minor),
    }))
    .filter((t) => t.planned > 0 || t.spent > 0 || t.income > 0)

export function spentByLine(spending: Spending): ReadonlyMap<string, number> {
  const spent = new Map<string, number>()
  for (const { budget_line_id: line, amount_minor } of spending) {
    if (line) spent.set(line, (spent.get(line) ?? 0) + amount_minor)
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
      const inStatus = (status: Allocation['status']) => sumOf(here.filter((a) => a.status === status), keptOf)
      return {
        currency,
        awaiting: inStatus('DRAFT'),
        approved: inStatus('APPROVED'),
        paid: inStatus('DISBURSED'),
        students: studentsReached(here.filter((a) => a.status !== 'DRAFT')),
      }
    })
    .filter((t) => t.awaiting > 0 || t.approved > 0 || t.paid > 0)
