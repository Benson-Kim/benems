import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { UserFacingError } from './errors'
import {
  archiveLine,
  archiveRecord,
  budgetLineStore,
  deleteLine,
  deleteRecord,
  financialRecordStore,
  restoreLine,
  restoreRecord,
  saveLine,
  saveRecord,
  type BudgetLine,
  type FinancialRecord,
} from './eventBudgets'
import {
  allocationStore,
  approveAllocation,
  archiveAllocation,
  deleteAllocation,
  restoreAllocation,
  saveAllocation,
  withdrawApproval,
  type MissionAllocation,
} from './missionAllocations'
import { ConflictError } from './mockStore'
import type { DutyScope } from './missionTypes'
import { setViewAs } from './session'
import { stubMemoryStorage } from './testStorage'

const event = (eventId: string): DutyScope[] => [{ kind: 'EVENT', eventId }]
const as = (role: string, scope: DutyScope[]) => setViewAs({ role, scope })

const seeded = <T,>(row: T | null | undefined, id: string): T => {
  if (!row) throw new Error(`${id} missing from the seed`)
  return row
}

/** The write must be refused for scope, never answered with the record's current state. */
async function expectScopeRefusal(write: Promise<unknown>) {
  const err = await write.then(
    () => null,
    (e: unknown) => e,
  )
  expect(err).toBeInstanceOf(UserFacingError)
  expect(err).not.toBeInstanceOf(ConflictError)
  expect((err as { current?: unknown }).current).toBeUndefined()
}

beforeEach(() => {
  stubMemoryStorage()
})

afterEach(() => {
  setViewAs(null)
})

describe('mission allocations from another mission', () => {
  // AL-001 and AL-003 belong to MT-2027; the caller coordinates MT-2026 only
  const otherMission = (id: string) => seeded(allocationStore.get(id), id)
  const versions = (stored: MissionAllocation) => [
    ['matching', stored.version],
    ['stale', stored.version + 7],
  ] as const

  it.each(['matching', 'stale'] as const)('refuses an edit under the caller mission on a %s version', async (kind) => {
    as('Mission coordinator', event('MT-2026'))
    const stored = otherMission('AL-003')
    const version = Object.fromEntries(versions(stored))[kind]
    await expectScopeRefusal(saveAllocation('MT-2026', stored, { ...stored, version }))
    expect(allocationStore.get('AL-003')).toEqual(stored)
  })

  it.each(['matching', 'stale'] as const)('refuses archive and restore on a %s version', async (kind) => {
    as('Mission coordinator', event('MT-2026'))
    const stored = otherMission('AL-003')
    const version = Object.fromEntries(versions(stored))[kind]
    const claimed = { ...stored, eventId: 'MT-2026', version }
    await expectScopeRefusal(archiveAllocation(claimed, 'Out of scope'))
    await expectScopeRefusal(restoreAllocation(claimed))
    expect(allocationStore.get('AL-003')).toEqual(stored)
  })

  it.each(['matching', 'stale'] as const)('refuses a delete on a %s version', async (kind) => {
    as('System Admin', event('MT-2026'))
    const stored = otherMission('AL-003')
    const version = Object.fromEntries(versions(stored))[kind]
    await expectScopeRefusal(deleteAllocation({ ...stored, eventId: 'MT-2026', version }))
    expect(allocationStore.get('AL-003')).toEqual(stored)
  })

  it.each(['matching', 'stale'] as const)('refuses approval and withdrawal on a %s version', async (kind) => {
    as('Mission coordinator', event('MT-2026'))
    const draft = otherMission('AL-003')
    const approved = otherMission('AL-001')
    const bump = kind === 'stale' ? 7 : 0
    await expectScopeRefusal(approveAllocation({ ...draft, version: draft.version + bump }))
    await expectScopeRefusal(approveAllocation({ ...draft, eventId: 'MT-2026', version: draft.version + bump }))
    await expectScopeRefusal(withdrawApproval({ ...approved, version: approved.version + bump }, 'Not mine'))
    await expectScopeRefusal(withdrawApproval({ ...approved, eventId: 'MT-2026', version: approved.version + bump }, 'Not mine'))
    expect(allocationStore.get('AL-003')).toEqual(draft)
    expect(allocationStore.get('AL-001')).toEqual(approved)
  })

  it('never hands a role without approval rights the current record on a stale version', async () => {
    as('Event coordinator', event('MT-2027'))
    const draft = otherMission('AL-003')
    const approved = otherMission('AL-001')
    await expectScopeRefusal(approveAllocation({ ...draft, version: draft.version + 7 }))
    await expectScopeRefusal(withdrawApproval({ ...approved, version: approved.version + 7 }, 'Not mine'))
  })

  it('still reports a conflict to an authorized coordinator on a stale version', async () => {
    as('Mission coordinator', event('MT-2027'))
    const draft = otherMission('AL-003')
    const err = await approveAllocation({ ...draft, version: draft.version + 7 }).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ConflictError)
    expect((err as ConflictError).current?.id).toBe('AL-003')
  })
})

describe('budget lines and records from another event', () => {
  // BL-003 and FR-003 belong to MT-2027; the caller coordinates EV-HAR-2027 only
  const line = () => seeded(budgetLineStore.get('BL-003'), 'BL-003')
  const record = () => seeded(financialRecordStore.get('FR-003'), 'FR-003')
  const bumpOf = (kind: 'matching' | 'stale') => (kind === 'stale' ? 7 : 0)
  const claimedLine = (kind: 'matching' | 'stale'): BudgetLine => ({ ...line(), eventId: 'EV-HAR-2027', version: line().version + bumpOf(kind) })
  const claimedRecord = (kind: 'matching' | 'stale'): FinancialRecord => ({ ...record(), eventId: 'EV-HAR-2027', version: record().version + bumpOf(kind) })

  it.each(['matching', 'stale'] as const)('refuses edits, archive and restore on a %s version', async (kind) => {
    as('Event coordinator', event('EV-HAR-2027'))
    const lineBefore = line()
    const recordBefore = record()
    const lineInput = { category: lineBefore.category, description: 'Taken over', currency: lineBefore.currency, plannedMinor: lineBefore.plannedMinor }
    const recordInput = {
      kind: recordBefore.kind,
      lineId: null,
      description: recordBefore.description,
      counterparty: recordBefore.counterparty,
      reference: 'TAKEN-1',
      currency: recordBefore.currency,
      amountMinor: recordBefore.amountMinor,
      occurredOn: recordBefore.occurredOn,
    }
    await expectScopeRefusal(saveLine('EV-HAR-2027', lineInput, claimedLine(kind)))
    await expectScopeRefusal(saveRecord('EV-HAR-2027', recordInput, claimedRecord(kind)))
    await expectScopeRefusal(archiveLine(claimedLine(kind), 'Out of scope'))
    await expectScopeRefusal(archiveRecord(claimedRecord(kind), 'Out of scope'))
    await expectScopeRefusal(restoreLine(claimedLine(kind)))
    await expectScopeRefusal(restoreRecord(claimedRecord(kind)))
    expect(budgetLineStore.get('BL-003')).toEqual(lineBefore)
    expect(financialRecordStore.get('FR-003')).toEqual(recordBefore)
  })

  it.each(['matching', 'stale'] as const)('refuses deletes on a %s version', async (kind) => {
    as('System Admin', event('EV-HAR-2027'))
    const lineBefore = line()
    const recordBefore = record()
    await expectScopeRefusal(deleteLine(claimedLine(kind)))
    await expectScopeRefusal(deleteRecord(claimedRecord(kind)))
    expect(budgetLineStore.get('BL-003')).toEqual(lineBefore)
    expect(financialRecordStore.get('FR-003')).toEqual(recordBefore)
  })

  it('refuses a coordinator of both events who names the wrong event', async () => {
    as('Event coordinator', [...event('EV-HAR-2027'), ...event('MT-2027')])
    const before = record()
    await expect(archiveRecord(claimedRecord('stale'), 'Wrong event')).rejects.toThrow(/belongs to a different event/)
    expect(financialRecordStore.get('FR-003')).toEqual(before)
  })
})
