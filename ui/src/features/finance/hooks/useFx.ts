import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import type { Currency } from '@/lib/money'
import { fxApi } from '../api/fxApi'
import type { FxQuote, FxQuoteInput, FxTransferInput } from '../api/fxTypes'
import type { Ref } from '../api/types'
import { RATE_WORDS, TRANSFER_WORDS } from '../model/errors'
import { paged } from './paging'
import { useFinanceKeys } from './useFinanceKeys'
import { useFinanceWrite } from './useFinanceWrite'

export function useFxQuotes() {
  const keys = useFinanceKeys()
  return useInfiniteQuery({ queryKey: keys.rates, ...paged((cursor, signal) => fxApi.listQuotes(cursor, signal)) })
}

/** Always read anew: a wire has to use the rate in use at that moment. */
export function useLatestQuote(base: Currency, quote: Currency, enabled = true) {
  const keys = useFinanceKeys()
  return useQuery({
    queryKey: keys.latestRate(base, quote),
    queryFn: ({ signal }) => fxApi.latestQuote(base, quote, signal),
    enabled: enabled && base !== quote,
    staleTime: 0,
  })
}

export function useFxTransfers() {
  const keys = useFinanceKeys()
  return useInfiniteQuery({ queryKey: keys.transfers, ...paged((cursor, signal) => fxApi.listTransfers(cursor, signal)) })
}

export function useFxLots(poolId: string) {
  const keys = useFinanceKeys()
  return useInfiniteQuery({ queryKey: keys.lots(poolId), ...paged((cursor, signal) => fxApi.listLots(poolId, cursor, signal)) })
}

export function useQuoteMutations() {
  const { form, change } = useFinanceWrite('change an exchange rate', RATE_WORDS, useFinanceKeys().pools)
  return {
    form,
    record: (input: FxQuoteInput, onSaved?: (saved: FxQuote) => void) =>
      change({ intent: ['rate', input], send: (key) => fxApi.recordQuote(input, { key }), stepUp: true, onSaved }),
    approve: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'approve'], send: (key) => fxApi.approveQuote(id, { key, version }), stepUp: true, onSaved }),
    reject: ({ id, version }: Ref, reason: string, onSaved?: () => void) =>
      change({ intent: [id, version, 'reject', reason], send: (key) => fxApi.rejectQuote(id, reason, { key, version }), stepUp: true, onSaved }),
  }
}

export function useTransferMutations() {
  const { form, change } = useFinanceWrite('move money between currencies', TRANSFER_WORDS, useFinanceKeys().pools)
  return {
    form,
    start: (input: FxTransferInput, onSaved?: () => void) =>
      change({ intent: ['wire', input], send: (key) => fxApi.startTransfer(input, { key }), stepUp: true, onSaved }),
    move: ({ id, version }: Ref, move: 'approve' | 'settle', onSaved?: () => void) =>
      change({ intent: [id, version, move], send: (key) => fxApi.moveTransfer(id, move, { key, version }), stepUp: true, onSaved }),
    cancel: ({ id, version }: Ref, reason: string, onSaved?: () => void) =>
      change({ intent: [id, version, 'cancel', reason], send: (key) => fxApi.cancelTransfer(id, reason, { key, version }), stepUp: true, onSaved }),
  }
}

export type QuoteMutations = ReturnType<typeof useQuoteMutations>
export type TransferMutations = ReturnType<typeof useTransferMutations>
