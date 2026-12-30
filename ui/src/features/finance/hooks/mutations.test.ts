import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authApi } from '@/lib/authApi'
import { UserFacingError } from '@/lib/errors'
import { signedInUser } from '@/lib/session'
import { ConflictError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import { financeApi } from '../api/financeApi'
import { financeKeys } from '../api/keys'
import type { FinanceApi } from '../api/types'
import { hookOnce, settled } from '../testHooks'
import { aLine, anAllocation, aPayment, aPool, aRecord, aRefund, aWithdrawal } from '../testRecords'
import { useAllocationMutations } from './useAllocations'
import { useLineMutations, useRecordMutations } from './useBudgetMutations'
import { usePoolMutations, useRefundMutations, useWithdrawalMutations } from './usePools'

const line = aLine()
const record = aRecord()
const allocation = anAllocation()
const pool = aPool()
const withdrawal = aWithdrawal()

const answer = (method: keyof FinanceApi) => vi.spyOn(financeApi, method as 'archiveLine').mockResolvedValue({} as never)
const optionsOf = (spy: ReturnType<typeof answer>, call = 0) => (spy.mock.calls[call] as unknown[]).at(-1) as { key: string; version?: number }
const lines = (client?: QueryClient) => hookOnce(() => useLineMutations('event-1'), client)
const records = (client?: QueryClient) => hookOnce(() => useRecordMutations('event-1'), client)
const allocations = (client?: QueryClient) => hookOnce(() => useAllocationMutations('event-1'), client)
const pools = (client?: QueryClient) => hookOnce(usePoolMutations, client)
const refunds = () => hookOnce(() => useRefundMutations(pool.id))
const withdrawals = (client?: QueryClient) => hookOnce(useWithdrawalMutations, client)

const payment = { fund_pool_id: pool.id, reference: '' }
const lineTerms = { category: 'TRAVEL', description: 'Bus', currency: 'KES', planned_minor: 1 } as const
const recordTerms = { kind: 'EXPENSE', description: 'Bus', counterparty: 'Synthetic Buses', reference: '', currency: 'KES', amount_minor: 1, occurred_on: '2026-01-05', budget_line_id: null } as const
const allocationTerms = { support_kind: 'SUPPORT', description: 'Books', currency: 'KES', amount_minor: 1 } as const

beforeEach(() => {
  stubMemoryStorage()
  authApi.clearStepUp()
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('ordinary changes name the version they were made against', () => {
  const cases: [keyof FinanceApi, () => void, number][] = [
    ['archiveLine', () => lines().archive(line, 'Entered twice'), 2],
    ['restoreLine', () => lines().restore(line), 2],
    ['updateRecord', () => records().update(record, { receipt_document_id: 'file-1' }), 3],
    ['archiveRecord', () => records().archive(record, 'Entered twice'), 3],
    ['restoreRecord', () => records().restore(record), 3],
    ['updateAllocation', () => allocations().update(allocation, { amount_minor: 5 }), 4],
    ['archiveAllocation', () => allocations().archive(allocation, 'Entered twice'), 4],
    ['restoreAllocation', () => allocations().restore(allocation), 4],
  ]
  it.each(cases)('%s', async (method, send, version) => {
    const spy = answer(method)
    send()
    await settled()
    expect(optionsOf(spy)).toEqual({ key: expect.any(String) as string, version })
  })
})

describe('changes that wait for a step-up check', () => {
  const cases: [keyof FinanceApi, () => () => void, number | undefined][] = [
    ['updateLine', () => { const m = lines(); return () => m.update(line, { planned_minor: 9 }) }, 2],
    ['deleteLine', () => { const m = lines(); return () => m.remove(line) }, 2],
    ['approveAllocation', () => { const m = allocations(); return () => m.approve(allocation) }, 4],
    ['withdrawApproval', () => { const m = allocations(); return () => m.sendBack(allocation, 'Wrong sum') }, 4],
    ['disburseAllocation', () => { const m = allocations(); return () => m.pay(allocation, payment) }, 4],
    ['deleteAllocation', () => { const m = allocations(); return () => m.remove(allocation) }, 4],
    ['createPool', () => { const m = pools(); return () => m.create({ code: 'A', name: 'A', currency: 'KES' }) }, undefined],
    ['updatePool', () => { const m = pools(); return () => m.update(pool, { name: 'B' }) }, 5],
    ['archivePool', () => { const m = pools(); return () => m.archive(pool, 'Closed') }, 5],
    ['restorePool', () => { const m = pools(); return () => m.restore(pool) }, 5],
    ['deposit', () => { const m = pools(); return () => m.deposit(pool.id, { amount_minor: 1, reference: '' }) }, undefined],
    ['recordRefund', () => { const m = refunds(); return () => m.record(aPayment(), { amount_minor: 1, reference: '' }) }, undefined],
    ['confirmRefund', () => { const m = refunds(); return () => m.confirm(aRefund()) }, 7],
    ['rejectRefund', () => { const m = refunds(); return () => m.reject(aRefund(), 'Not on the statement') }, 7],
    ['requestWithdrawal', () => { const m = withdrawals(); return () => m.ask(pool.id, { amount_minor: 1, purpose: 'Rent', reference: '' }) }, undefined],
    ['approveWithdrawal', () => { const m = withdrawals(); return () => m.approve(withdrawal, '') }, 6],
    ['rejectWithdrawal', () => { const m = withdrawals(); return () => m.reject(withdrawal, 'Not agreed') }, 6],
    ['executeWithdrawal', () => { const m = withdrawals(); return () => m.payOut(withdrawal) }, 6],
  ]
  it.each(cases)('%s', async (method, prepare, version) => {
    const spy = answer(method)
    const send = prepare()
    send()
    await settled()
    expect(spy).not.toHaveBeenCalled()
    await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
    send()
    await settled()
    expect(spy).toHaveBeenCalledOnce()
    expect(optionsOf(spy).version).toBe(version)
  })
})

describe('the key a payment is sent with', () => {
  beforeEach(() => authApi.verifyStepUp({ kind: 'totp', code: '123456' }))

  it('stays the same after a lost answer, so the money leaves once', async () => {
    const spy = vi.spyOn(financeApi, 'disburseAllocation').mockRejectedValue(new Error('offline'))
    const { pay } = allocations()
    for (const input of [payment, payment, { ...payment, reference: 'TT-9' }]) {
      pay(allocation, input)
      await settled()
    }
    const [first, retry, other] = [0, 1, 2].map((call) => optionsOf(spy as never, call).key)
    expect(retry).toBe(first)
    expect(other).not.toBe(first)
  })

  it.each([
    ['createLine', () => lines().create, lineTerms],
    ['createRecord', () => records().create, recordTerms],
    ['createAllocation', () => allocations().create, allocationTerms],
  ] as const)('stays the same when a new row is saved again after a lost answer: %s', async (method, open, terms) => {
    const spy = vi.spyOn(financeApi, method as 'archiveLine').mockRejectedValue(new Error('offline'))
    const create = open() as (input: unknown) => void
    create({ ...terms })
    await settled()
    create({ ...terms })
    await settled()
    expect(optionsOf(spy, 1).key).toBe(optionsOf(spy).key)
  })

  it('goes out once for a double click', async () => {
    const spy = answer('deposit')
    const { deposit } = pools()
    deposit(pool.id, { amount_minor: 1, reference: '' })
    deposit(pool.id, { amount_minor: 1, reference: '' })
    await settled()
    expect(spy).toHaveBeenCalledOnce()
  })

  it('is new for the same deposit made again on purpose', async () => {
    const spy = answer('deposit')
    const { deposit } = pools()
    deposit(pool.id, { amount_minor: 1, reference: '' })
    await settled()
    deposit(pool.id, { amount_minor: 1, reference: '' })
    await settled()
    expect(optionsOf(spy, 1).key).not.toBe(optionsOf(spy).key)
  })
})

describe('what is read again afterwards', () => {
  const keys = financeKeys(signedInUser.sessionEpoch)
  const loaded = () => {
    const client = new QueryClient()
    client.setQueryData(keys.lines('event-1', false), {})
    client.setQueryData(keys.lines('event-2', false), {})
    client.setQueryData(keys.poolList(false), {})
    return client
  }
  const isOld = (client: QueryClient, key: readonly unknown[]) => client.getQueryState(key)?.isInvalidated

  it('is that event’s money for a budget change', async () => {
    answer('createLine')
    const client = loaded()
    const onSaved = vi.fn()
    lines(client).create(lineTerms, onSaved)
    await settled()
    expect(onSaved).toHaveBeenCalledOnce()
    expect(isOld(client, keys.lines('event-1', false))).toBe(true)
    expect(isOld(client, keys.lines('event-2', false))).toBe(false)
    expect(isOld(client, keys.poolList(false))).toBe(false)
  })

  it('includes the pools for a payment', async () => {
    await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
    answer('disburseAllocation')
    const client = loaded()
    allocations(client).pay(allocation, payment)
    await settled()
    expect(isOld(client, keys.poolList(false))).toBe(true)
  })

  it('happens after a conflict too, without saying it was saved', async () => {
    vi.spyOn(financeApi, 'archiveLine').mockRejectedValue(new ConflictError(null))
    const client = loaded()
    const onSaved = vi.fn()
    lines(client).archive(line, 'Entered twice', onSaved)
    await settled()
    expect(onSaved).not.toHaveBeenCalled()
    expect(isOld(client, keys.lines('event-1', false))).toBe(true)
  })

  it('is nothing when a rule refuses the change', async () => {
    vi.spyOn(financeApi, 'createLine').mockRejectedValue(new UserFacingError('This event is archived.', { code: 'conflict' }))
    const client = loaded()
    lines(client).create(lineTerms)
    await settled()
    expect(isOld(client, keys.lines('event-1', false))).toBe(false)
  })
})
