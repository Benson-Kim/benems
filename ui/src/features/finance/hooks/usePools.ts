import { useInfiniteQuery } from '@tanstack/react-query'
import { financeApi } from '../api/financeApi'
import type { DepositInput, FundPoolInput, PoolMovement, Ref, RefundInput, WithdrawalInput } from '../api/types'
import { POOL_WORDS, REFUND_WORDS, WITHDRAWAL_WORDS } from '../model/errors'
import { paged } from './paging'
import { useFinanceKeys } from './useFinanceKeys'
import { useFinanceWrite } from './useFinanceWrite'

export function usePools({ archived, enabled }: { archived: boolean; enabled: boolean }) {
  const keys = useFinanceKeys()
  return useInfiniteQuery({
    queryKey: keys.poolList(archived),
    ...paged((cursor, signal) => financeApi.listPools(archived, cursor, signal)),
    enabled,
  })
}

export function usePoolMovements(poolId: string) {
  const keys = useFinanceKeys()
  return useInfiniteQuery({ queryKey: keys.movements(poolId), ...paged((cursor, signal) => financeApi.listMovements(poolId, cursor, signal)) })
}

export function usePoolRefunds(poolId: string) {
  const keys = useFinanceKeys()
  return useInfiniteQuery({ queryKey: keys.refunds(poolId), ...paged((cursor, signal) => financeApi.listRefunds(poolId, cursor, signal)) })
}

export function usePoolWithdrawals(poolId: string) {
  const keys = useFinanceKeys()
  return useInfiniteQuery({ queryKey: keys.withdrawals(poolId), ...paged((cursor, signal) => financeApi.listWithdrawals(poolId, cursor, signal)) })
}

export function usePoolMutations() {
  const { form, change } = useFinanceWrite('change a fund pool', POOL_WORDS, useFinanceKeys().pools)
  return {
    form,
    create: (input: FundPoolInput, onSaved?: () => void) =>
      change({ intent: ['create', input], send: (key) => financeApi.createPool(input, { key }), stepUp: true, onSaved }),
    update: ({ id, version }: Ref, changes: Partial<Pick<FundPoolInput, 'code' | 'name'>>, onSaved?: () => void) =>
      change({ intent: [id, version, 'update', changes], send: (key) => financeApi.updatePool(id, changes, { key, version }), stepUp: true, onSaved }),
    archive: ({ id, version }: Ref, reason: string, onSaved?: () => void) =>
      change({ intent: [id, version, 'archive', reason], send: (key) => financeApi.archivePool(id, reason, { key, version }), stepUp: true, onSaved }),
    restore: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'restore'], send: (key) => financeApi.restorePool(id, { key, version }), stepUp: true, onSaved }),
    deposit: (id: string, input: DepositInput, onSaved?: () => void) =>
      change({ intent: [id, 'deposit', input], send: (key) => financeApi.deposit(id, input, { key }), stepUp: true, onSaved }),
  }
}

/** Money back from an allocation changes its event as well as the pool, so every finance list is read again. */
export function useRefundMutations(poolId: string) {
  const { form, change } = useFinanceWrite('record or decide on a refund', REFUND_WORDS, useFinanceKeys().all)
  return {
    form,
    record: ({ id }: Pick<PoolMovement, 'id'>, input: RefundInput, onSaved?: () => void) =>
      change({ intent: [poolId, id, 'refund', input], send: (key) => financeApi.recordRefund(poolId, id, input, { key }), stepUp: true, onSaved }),
    confirm: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'confirm'], send: (key) => financeApi.confirmRefund(id, { key, version }), stepUp: true, onSaved }),
    reject: ({ id, version }: Ref, reason: string, onSaved?: () => void) =>
      change({ intent: [id, version, 'reject', reason], send: (key) => financeApi.rejectRefund(id, reason, { key, version }), stepUp: true, onSaved }),
  }
}

export function useWithdrawalMutations() {
  const { form, change } = useFinanceWrite('decide on a withdrawal', WITHDRAWAL_WORDS, useFinanceKeys().pools)
  return {
    form,
    ask: (poolId: string, input: WithdrawalInput, onSaved?: () => void) =>
      change({ intent: [poolId, 'ask', input], send: (key) => financeApi.requestWithdrawal(poolId, input, { key }), stepUp: true, onSaved }),
    approve: ({ id, version }: Ref, note: string, onSaved?: () => void) =>
      change({ intent: [id, version, 'approve', note], send: (key) => financeApi.approveWithdrawal(id, note, { key, version }), stepUp: true, onSaved }),
    reject: ({ id, version }: Ref, note: string, onSaved?: () => void) =>
      change({ intent: [id, version, 'reject', note], send: (key) => financeApi.rejectWithdrawal(id, note, { key, version }), stepUp: true, onSaved }),
    payOut: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'pay-out'], send: (key) => financeApi.executeWithdrawal(id, { key, version }), stepUp: true, onSaved }),
  }
}
