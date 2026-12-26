import { isApiMode } from './apiClient'
import { localTodayIso, partsOfIso } from './dates'
import { UserFacingError } from './errors'
import { ConflictError, createMockStore, type Draft, type MockStore, type StoredRecord } from './mockStore'
import { loadedOnDemand } from './serverRecords'
import { eventStore } from './eventStore'
import { eventContext, eventIsReadable } from './authContext'
import { assertAllowed, type Action } from './permissions'
import { signedInUser } from './session'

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
  serverStore: loadedOnDemand<BudgetLine>(),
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
  serverStore: loadedOnDemand<FinancialRecord>(),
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
  const match = /^\s*(\d{1,12})(?:\.(\d{0,2}))?\s*$/.exec(text.replace(/,/g, ''))
  if (!match) return null
  return Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0'))
}

const safeMinor = (minor: number) => (Number.isFinite(minor) ? (minor === 0 ? 0 : minor) : 0)

export const amountText = (minor: number) => (safeMinor(minor) / 100).toFixed(2)

export const formatMoney = (minor: number, currency: Currency) =>
  `${currency} ${(safeMinor(minor) / 100).toLocaleString('en-KE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

const active = <T extends StoredRecord>(rows: readonly T[]) => rows.filter((r) => !r.archivedAt)

export const linesOf = (eventId: string) => budgetLineStore.list().filter((l) => l.eventId === eventId)
export const recordsOf = (eventId: string) => financialRecordStore.list().filter((r) => r.eventId === eventId)

export const spentOn = (line: BudgetLine, records: readonly FinancialRecord[]) =>
  active(records)
    .filter((r) => r.lineId === line.id && r.kind === 'EXPENSE' && r.currency === line.currency)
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
  if (!budgetCategories.includes(input.category)) return 'Choose a budget category.'
  if (!input.description.trim()) return 'Describe what this budget line is for.'
  if (!currencies.includes(input.currency)) return 'Choose a currency.'
  if (!Number.isSafeInteger(input.plannedMinor) || input.plannedMinor <= 0) return 'Enter a planned amount above zero, with at most two decimals.'
  return null
}

export function recordProblem(eventId: string, input: RecordInput, ownId?: string): string | null {
  if (!recordKinds.includes(input.kind)) return 'Choose whether this record is an expense or income.'
  if (!input.description.trim()) return 'Describe this record.'
  if (!input.counterparty.trim()) return 'Enter who was paid or who paid.'
  if (!input.occurredOn || !partsOfIso(input.occurredOn)) return 'Enter a valid payment date.'
  if (input.occurredOn > localTodayIso()) return 'Payment date cannot be in the future.'
  if (!currencies.includes(input.currency)) return 'Choose a currency.'
  if (!Number.isSafeInteger(input.amountMinor) || input.amountMinor <= 0) return 'Enter an amount above zero, with at most two decimals.'
  const ref = input.reference.trim().toLowerCase()
  if (ref && active(recordsOf(eventId)).some((r) => r.id !== ownId && r.reference.trim().toLowerCase() === ref)) {
    return `Reference "${input.reference.trim()}" is already recorded on this event.`
  }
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

/**
 * Scope is settled against the stored record before its version is compared, so a caller outside the
 * record's event never learns its current state from a conflict, and a record from another event is
 * never changed under the caller's event.
 */
export function latestInEvent<T extends StoredRecord & { eventId: string }>(
  store: MockStore<T>,
  base: Pick<T, 'id' | 'version'>,
  expectedEventId: string,
  authorize: (stored: T) => void,
  elsewhere: string,
): T {
  const stored = store.get(base.id)
  if (!stored) throw new ConflictError(null)
  authorize(stored)
  if (stored.eventId !== expectedEventId) throw new UserFacingError(elsewhere)
  if (stored.version !== base.version) throw new ConflictError(stored)
  return stored
}

const allowedOn = (action: Action) => (stored: { eventId: string }) =>
  assertAllowed(signedInUser, action, eventContext(stored.eventId))

const lineIn = (base: BudgetLine, eventId: string, action: Action) =>
  latestInEvent(budgetLineStore, base, eventId, allowedOn(action), 'This budget line belongs to a different event.')

const recordIn = (base: FinancialRecord, eventId: string, action: Action) =>
  latestInEvent(financialRecordStore, base, eventId, allowedOn(action), 'This record belongs to a different event.')

export interface Refusals {
  archived: string
  deleted: string
}

const budgetRefusals: Refusals = {
  archived: 'This event is archived. Restore it before changing its budget.',
  deleted: 'This event has been deleted, so its budget can no longer be changed.',
}

export const settle = async <T>(
  eventId: string,
  work: () => T | Promise<T>,
  refusals: Refusals = budgetRefusals,
  allowCancelled = false,
): Promise<T> => {
  if (!isApiMode) {
    await new Promise((resolve) => setTimeout(resolve, 120))
  }
  const event = await eventStore.refreshOne(eventId)
  if (!event) throw new UserFacingError(refusals.deleted)
  if (event.archivedAt) throw new UserFacingError(refusals.archived)
  if (!allowCancelled && event.phase === 'CANCELLED') {
    throw new UserFacingError('This event is cancelled, so its budget can no longer be changed.')
  }
  return await work()
}

/** Event roles that take part in an event without handling its money. */
const NO_FINANCE_ROLES: ReadonlySet<string> = new Set(['Mission team member', 'Selected graduate facilitator'])

export const canSeeEventFinances = (eventId: string) => eventIsReadable(eventId) && !NO_FINANCE_ROLES.has(signedInUser.role)

export async function fetchEventBudget(eventId: string): Promise<{ lines: BudgetLine[]; records: FinancialRecord[] }> {
  if (!canSeeEventFinances(eventId)) return { lines: [], records: [] }
  await Promise.all([budgetLineStore.refresh(), financialRecordStore.refresh()])
  return { lines: linesOf(eventId), records: recordsOf(eventId) }
}

export const saveLine = (eventId: string, input: LineInput, base?: BudgetLine) =>
  settle(eventId, async () => {
    assertAllowed(signedInUser, 'budget.edit', eventContext(eventId))
    await Promise.all([budgetLineStore.refresh(), financialRecordStore.refresh()])
    const clean: LineInput = { ...input, description: input.description.trim() }
    checked(lineProblem(clean))
    if (!base) return budgetLineStore.createAsync({ ...clean, eventId })
    const stored = lineIn(base, eventId, 'budget.edit')
    if (stored.archivedAt) throw new UserFacingError('Restore this budget line before editing it.')
    if (stored.currency !== clean.currency && recordsOf(eventId).some((r) => r.lineId === stored.id))
      throw new UserFacingError('Records are charged to this line, some possibly archived. Move or delete them before changing its currency.')
    return budgetLineStore.updateAsync(stored.id, stored.version, clean)
  })

export const saveRecord = (eventId: string, input: RecordInput, base?: FinancialRecord) =>
  settle(eventId, async () => {
    assertAllowed(signedInUser, 'budget.edit', eventContext(eventId))
    await Promise.all([budgetLineStore.refresh(), financialRecordStore.refresh()])
    const clean: RecordInput = {
      ...input,
      description: input.description.trim(),
      counterparty: input.counterparty.trim(),
      reference: input.reference.trim(),
    }
    checked(recordProblem(eventId, clean, base?.id))
    if (!base) return financialRecordStore.createAsync({ ...clean, eventId })
    const stored = recordIn(base, eventId, 'budget.edit')
    if (stored.archivedAt) throw new UserFacingError('Restore this record before editing it.')
    return financialRecordStore.updateAsync(stored.id, stored.version, clean)
  })

export const archiveLine = (line: BudgetLine, reason: string) =>
  settle(line.eventId, async () => {
    assertAllowed(signedInUser, 'budget.edit', eventContext(line.eventId))
    const cleanReason = reason.trim()
    if (!cleanReason) throw new UserFacingError('Give a reason for archiving this budget line.')
    await Promise.all([budgetLineStore.refresh(), financialRecordStore.refresh()])
    const stored = lineIn(line, line.eventId, 'budget.edit')
    if (stored.archivedAt) throw new UserFacingError('This budget line is already archived.')
    if (active(recordsOf(line.eventId)).some((r) => r.lineId === stored.id))
      throw new UserFacingError('Payments are charged to this line. Archive or move them first.')
    return budgetLineStore.archiveAsync(stored.id, stored.version, cleanReason)
  }, budgetRefusals, true)

export const archiveRecord = (record: FinancialRecord, reason: string) =>
  settle(record.eventId, async () => {
    assertAllowed(signedInUser, 'budget.edit', eventContext(record.eventId))
    const cleanReason = reason.trim()
    if (!cleanReason) throw new UserFacingError('Give a reason for archiving this record.')
    await financialRecordStore.refresh()
    const stored = recordIn(record, record.eventId, 'budget.edit')
    if (stored.archivedAt) throw new UserFacingError('This record is already archived.')
    return financialRecordStore.archiveAsync(stored.id, stored.version, cleanReason)
  }, budgetRefusals, true)

export const restoreLine = (line: BudgetLine) =>
  settle(line.eventId, async () => {
    assertAllowed(signedInUser, 'budget.edit', eventContext(line.eventId))
    await budgetLineStore.refresh()
    const stored = lineIn(line, line.eventId, 'budget.edit')
    if (!stored.archivedAt) throw new UserFacingError('This budget line is already active.')
    return budgetLineStore.restoreAsync(stored.id, stored.version)
  })

export const restoreRecord = (record: FinancialRecord) =>
  settle(record.eventId, async () => {
    assertAllowed(signedInUser, 'budget.edit', eventContext(record.eventId))
    await Promise.all([budgetLineStore.refresh(), financialRecordStore.refresh()])
    const stored = recordIn(record, record.eventId, 'budget.edit')
    if (!stored.archivedAt) throw new UserFacingError('This record is already active.')
    const line = stored.lineId ? budgetLineStore.get(stored.lineId) : undefined
    if (line?.archivedAt) throw new UserFacingError(`Restore the budget line "${line.description}" first. This record is charged to it.`)
    checked(recordProblem(stored.eventId, stored, stored.id))
    return financialRecordStore.restoreAsync(stored.id, stored.version)
  })

export const deleteLine = (line: BudgetLine) =>
  settle(line.eventId, async () => {
    assertAllowed(signedInUser, 'budget.delete', eventContext(line.eventId))
    await Promise.all([budgetLineStore.refresh(), financialRecordStore.refresh()])
    const stored = lineIn(line, line.eventId, 'budget.delete')
    if (!stored.archivedAt) throw new UserFacingError('Archive this budget line before deleting it.')
    if (recordsOf(line.eventId).some((r) => r.lineId === line.id))
      throw new UserFacingError('Records are still charged to this line, some of them archived. Delete or move them first.')
    await budgetLineStore.removeAsync(stored.id, stored.version)
  }, budgetRefusals, true)

export const deleteRecord = (record: FinancialRecord) =>
  settle(record.eventId, async () => {
    assertAllowed(signedInUser, 'budget.delete', eventContext(record.eventId))
    await financialRecordStore.refresh()
    const stored = recordIn(record, record.eventId, 'budget.delete')
    if (!stored.archivedAt) throw new UserFacingError('Archive this record before deleting it.')
    await financialRecordStore.removeAsync(stored.id, stored.version)
  }, budgetRefusals, true)

const counted = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

export const budgetFootprint = (eventId: string) => {
  const lines = linesOf(eventId).length
  const records = recordsOf(eventId).length
  const parts = [lines && counted(lines, 'budget line', 'budget lines'), records && counted(records, 'payment or income record', 'payment and income records')]
  return parts.filter(Boolean).join(' and ') || null
}

export async function retireAsync<T extends StoredRecord>(store: MockStore<T>, rows: readonly T[]) {
  for (const row of rows) {
    const version = row.archivedAt
      ? row.version
      : (await store.archiveAsync(row.id, row.version, 'The event was deleted')).version
    await store.removeAsync(row.id, version)
  }
}

export async function removeBudgetOfDeletedEvent(eventId: string) {
  assertAllowed(signedInUser, 'event.delete', eventContext(eventId))
  const parent = eventStore.get(eventId)
  if (!parent || !parent.archivedAt) throw new Error(`${eventId} is not archived, so its budget is kept`)
  await Promise.all([financialRecordStore.refresh(), budgetLineStore.refresh()])
  await retireAsync(financialRecordStore, recordsOf(eventId))
  await retireAsync(budgetLineStore, linesOf(eventId))
}

export const budgetKey = (eventId: string) => ['eventBudget', eventId] as const
