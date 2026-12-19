import { UserFacingError } from './errors'
import { createMockStore, type Draft, type MockStore, type StoredRecord } from './mockStore'
import { eventStore } from './eventStore'

export const currencies = ['KES', 'USD'] as const
export type Currency = (typeof currencies)[number]

export const budgetCategories = ['TRAVEL', 'ACCOMMODATION', 'MEALS', 'VENUE', 'MATERIALS', 'SUPPORT', 'OTHER'] as const
export type BudgetCategory = (typeof budgetCategories)[number]

export const recordKinds = ['EXPENSE', 'INCOME'] as const
export type RecordKind = (typeof recordKinds)[number]

export interface BudgetLine extends StoredRecord {
  eventId: string
  category: BudgetCategory
  description: string
  currency: Currency
  plannedMinor: number
}

export interface FinancialRecord extends StoredRecord {
  eventId: string
  lineId: string | null
  kind: RecordKind
  description: string
  counterparty: string
  reference: string
  currency: Currency
  amountMinor: number
  occurredOn: string
}

export const sequence = (prefix: string) => (taken: ReadonlySet<string>) => {
  let n = taken.size + 1
  while (taken.has(`${prefix}-${String(n).padStart(3, '0')}`)) n += 1
  return `${prefix}-${String(n).padStart(3, '0')}`
}

const fresh = { version: 1, archivedAt: null } as const

export const budgetLineStore = createMockStore<BudgetLine>({
  key: 'budgetLines',
  revision: 1,
  nextId: sequence('BL'),
  seed: [
    { ...fresh, id: 'BL-001', eventId: 'EV-HAR-2027', category: 'VENUE', description: 'Hall hire and chairs', currency: 'KES', plannedMinor: 4500000 },
    { ...fresh, id: 'BL-002', eventId: 'EV-HAR-2027', category: 'MEALS', description: 'Lunch for volunteers', currency: 'KES', plannedMinor: 1800000 },
    { ...fresh, id: 'BL-003', eventId: 'MT-2027', category: 'TRAVEL', description: 'Ground transport, Nairobi to Meru', currency: 'KES', plannedMinor: 12000000 },
    { ...fresh, id: 'BL-004', eventId: 'MT-2027', category: 'ACCOMMODATION', description: 'Team lodging, seven nights', currency: 'USD', plannedMinor: 840000 },
  ],
})

export const financialRecordStore = createMockStore<FinancialRecord>({
  key: 'financialRecords',
  revision: 1,
  nextId: sequence('FR'),
  seed: [
    { ...fresh, id: 'FR-001', eventId: 'EV-HAR-2027', lineId: 'BL-001', kind: 'EXPENSE', description: 'Hall deposit', counterparty: 'Synthetic Hall Ltd', reference: 'RCPT-1001', currency: 'KES', amountMinor: 2000000, occurredOn: '2026-10-02' },
    { ...fresh, id: 'FR-002', eventId: 'EV-HAR-2027', lineId: null, kind: 'INCOME', description: 'Pledges received', counterparty: 'Harambee guests', reference: 'PLG-2027-01', currency: 'KES', amountMinor: 7500000, occurredOn: '2026-10-20' },
    { ...fresh, id: 'FR-003', eventId: 'MT-2027', lineId: 'BL-004', kind: 'EXPENSE', description: 'Lodging deposit', counterparty: 'Synthetic Guest House', reference: 'INV-4410', currency: 'USD', amountMinor: 300000, occurredOn: '2026-10-28' },
  ],
})

export type LineInput = Omit<Draft<BudgetLine>, 'eventId'>
export type RecordInput = Omit<Draft<FinancialRecord>, 'eventId'>

export const toMinor = (text: string): number | null => {
  const match = /^\s*(\d{1,12})(?:\.(\d{1,2}))?\s*$/.exec(text.replace(/,/g, ''))
  if (!match) return null
  return Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0'))
}

export const amountText = (minor: number) => (minor / 100).toFixed(2)

export const formatMoney =(minor: number, currency: Currency) =>
  `${currency} ${(minor / 100).toLocaleString('en-KE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

const active = <T extends StoredRecord>(rows: readonly T[]) => rows.filter((r) => !r.archivedAt)

export const linesOf = (eventId: string) => budgetLineStore.list().filter((l) => l.eventId === eventId)
export const recordsOf = (eventId: string) => financialRecordStore.list().filter((r) => r.eventId === eventId)

export const spentOn = (line: BudgetLine, records: readonly FinancialRecord[]) =>
  active(records)
    .filter((r) => r.lineId === line.id && r.kind === 'EXPENSE')
    .reduce((sum, r) => sum + r.amountMinor, 0)

export interface CurrencyTotals {
  currency: Currency
  planned: number
  spent: number
  income: number
}

export function totalsOf(lines: readonly BudgetLine[], records: readonly FinancialRecord[]): CurrencyTotals[] {
  return currencies
    .map((currency) => {
      const inCurrency = active(records).filter((r) => r.currency === currency)
      const sum = (kind: RecordKind) => inCurrency.filter((r) => r.kind === kind).reduce((s, r) => s + r.amountMinor, 0)
      return {
        currency,
        planned: active(lines).filter((l) => l.currency === currency).reduce((s, l) => s + l.plannedMinor, 0),
        spent: sum('EXPENSE'),
        income: sum('INCOME'),
      }
    })
    .filter((t) => t.planned || t.spent || t.income)
}

export function lineProblem(input: LineInput): string | null {
  if (!input.description.trim()) return 'Describe what this budget line is for.'
  if (!Number.isSafeInteger(input.plannedMinor) || input.plannedMinor <= 0) return 'Enter a planned amount above zero, with at most two decimals.'
  return null
}

export function recordProblem(eventId: string, input: RecordInput): string | null {
  if (!input.description.trim()) return 'Describe this record.'
  if (!input.counterparty.trim()) return 'Enter who was paid or who paid.'
  if (!input.occurredOn) return 'Enter the date of the payment.'
  if (!Number.isSafeInteger(input.amountMinor) || input.amountMinor <= 0) return 'Enter an amount above zero, with at most two decimals.'
  if (input.lineId) {
    const line = budgetLineStore.get(input.lineId)
    if (!line || line.eventId !== eventId || line.archivedAt) return 'Choose a budget line from this event.'
    if (input.kind !== 'EXPENSE') return 'Only expenses are charged to a budget line.'
    if (line.currency !== input.currency) return `This budget line is in ${line.currency}. Record the payment in ${line.currency}.`
  }
  return null
}

const checked = (problem: string | null) => {
  if (problem) throw new UserFacingError(problem)
}

export interface Refusals {
  archived: string
  deleted: string
}

const budgetRefusals: Refusals = {
  archived: 'This event is archived. Restore it before changing its budget.',
  deleted: 'This event has been deleted, so its budget can no longer be changed.',
}

export const settle = <T>(
  eventId: string,
  work: () => T,
  refusals: Refusals = budgetRefusals,
) => new Promise<T>((resolve, reject) => setTimeout(() => {
  try {
    const event = eventStore.get(eventId)
    if (!event) throw new UserFacingError(refusals.deleted)
    if (event.archivedAt) throw new UserFacingError(refusals.archived)
    resolve(work())
  } catch (err) {
    reject(err)
  }
}, 120))

export const saveLine = (eventId: string, input: LineInput, base?: BudgetLine) =>
  settle(eventId, () => {
    checked(lineProblem(input))
    if (base && base.currency !== input.currency && active(recordsOf(eventId)).some((r) => r.lineId === base.id))
      throw new UserFacingError('This line already has payments. Archive them before changing its currency.')
    return base ? budgetLineStore.update(base.id, base.version, input) : budgetLineStore.create({ ...input, eventId })
  })

export const saveRecord = (eventId: string, input: RecordInput, base?: FinancialRecord) =>
  settle(eventId, () => {
    checked(recordProblem(eventId, input))
    return base ? financialRecordStore.update(base.id, base.version, input) : financialRecordStore.create({ ...input, eventId })
  })

export const archiveLine = (line: BudgetLine, reason: string) =>
  settle(line.eventId, () => {
    if (active(recordsOf(line.eventId)).some((r) => r.lineId === line.id))
      throw new UserFacingError('Payments are charged to this line. Archive or move them first.')
    return budgetLineStore.archive(line.id, line.version, reason)
  })

export const archiveRecord = (record: FinancialRecord, reason: string) =>
  settle(record.eventId, () => financialRecordStore.archive(record.id, record.version, reason))

export const restoreLine = (line: BudgetLine) => settle(line.eventId, () => budgetLineStore.restore(line.id, line.version))

export const restoreRecord = (record: FinancialRecord) =>
  settle(record.eventId, () => {
    const line = record.lineId ? budgetLineStore.get(record.lineId) : undefined
    if (line?.archivedAt) throw new UserFacingError(`Restore the budget line "${line.description}" first. This record is charged to it.`)
    return financialRecordStore.restore(record.id, record.version)
  })

export const deleteLine = (line: BudgetLine) =>
  settle(line.eventId, () => {
    if (recordsOf(line.eventId).some((r) => r.lineId === line.id))
      throw new UserFacingError('Records are still charged to this line, some of them archived. Delete or move them first.')
    budgetLineStore.remove(line.id, line.version)
  })

export const deleteRecord = (record: FinancialRecord) =>
  settle(record.eventId, () => financialRecordStore.remove(record.id, record.version))

const counted = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

export const budgetFootprint = (eventId: string) => {
  const lines = linesOf(eventId).length
  const records = recordsOf(eventId).length
  const parts = [lines && counted(lines, 'budget line', 'budget lines'), records && counted(records, 'payment or income record', 'payment and income records')]
  return parts.filter(Boolean).join(' and ') || null
}

export const retire = <T extends StoredRecord>(store: MockStore<T>, rows: readonly T[]) =>
  rows.forEach((row) => store.remove(row.id, row.archivedAt ? row.version : store.archive(row.id, row.version, 'The event was deleted').version))

export const removeBudgetOfDeletedEvent = (eventId: string) => {
  if (eventStore.get(eventId)) throw new Error(`${eventId} still exists, so its budget is kept`)
  retire(financialRecordStore, recordsOf(eventId))
  retire(budgetLineStore, linesOf(eventId))
}

export const budgetKey = (eventId: string) => ['eventBudget', eventId] as const
