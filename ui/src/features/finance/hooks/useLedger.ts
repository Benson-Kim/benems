import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { organizationContext } from '@/lib/authContext'
import { can, type Action } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { ledgerApi } from '../api/ledgerApi'
import type { AccountChanges, AccountInput, PeriodMove, SeenTarget, VoucherInput } from '../api/ledgerTypes'
import type { Ref } from '../api/types'
import { ACCOUNT_WORDS, PERIOD_WORDS, VOUCHER_WORDS } from '../model/errors'
import { paged } from './paging'
import { useFinanceKeys } from './useFinanceKeys'
import { useFinanceWrite } from './useFinanceWrite'

export function useLedgerAccess() {
  const user = useSignedInUser()
  const may = (action: Action) => can(user, action, organizationContext())
  return {
    personId: user.accountId || user.memberId,
    canView: may('finance.ledger.view'),
    canKeep: may('finance.ledger.keep'),
    canApprove: may('finance.ledger.approve'),
    /** May seal a voucher for safeguarding, and see those that are. */
    isCleared: user.hasSafeguardingGrant,
  }
}

export function useAccounts() {
  const keys = useFinanceKeys()
  return useQuery({ queryKey: keys.accounts, queryFn: ({ signal }) => ledgerApi.listAccounts(signal) })
}

export function useFiscalYears() {
  const keys = useFinanceKeys()
  return useQuery({ queryKey: keys.fiscalYears, queryFn: ({ signal }) => ledgerApi.listYears(signal) })
}

export function useTrialBalance(asOf: string) {
  const keys = useFinanceKeys()
  return useQuery({ queryKey: keys.trialBalance(asOf), queryFn: ({ signal }) => ledgerApi.trialBalance(asOf, signal) })
}

export function useVouchers() {
  const keys = useFinanceKeys()
  return useInfiniteQuery({ queryKey: keys.vouchers, ...paged((cursor, signal) => ledgerApi.listVouchers(cursor, signal)) })
}

export function useJournalEntries() {
  const keys = useFinanceKeys()
  return useInfiniteQuery({ queryKey: keys.entries, ...paged((cursor, signal) => ledgerApi.listEntries(cursor, signal)) })
}

/** Always read anew: where undoing an entry is counted changes when somebody closes a period. */
export function useJournalEntry(id: string) {
  const keys = useFinanceKeys()
  return useQuery({ queryKey: keys.entry(id), queryFn: ({ signal }) => ledgerApi.getEntry(id, signal), staleTime: 0, gcTime: 0 })
}

export function useAccountMutations() {
  const { form, change } = useFinanceWrite('change the chart of accounts', ACCOUNT_WORDS, useFinanceKeys().ledger)
  return {
    form,
    create: (input: AccountInput, onSaved?: () => void) =>
      change({ intent: ['create', input], send: (key) => ledgerApi.createAccount(input, { key }), stepUp: true, onSaved }),
    update: ({ id, version }: Ref, changes: AccountChanges, onSaved?: () => void) =>
      change({ intent: [id, version, changes], send: (key) => ledgerApi.updateAccount(id, changes, { key, version }), stepUp: true, onSaved }),
  }
}

export function usePeriodMutations() {
  const { form, change } = useFinanceWrite('open or close a fiscal period', PERIOD_WORDS, useFinanceKeys().ledger)
  return {
    form,
    createYear: (input: { name: string; starts_on: string }, onSaved?: () => void) =>
      change({ intent: ['year', input], send: (key) => ledgerApi.createYear(input, { key }), stepUp: true, onSaved }),
    move: ({ id, version }: Ref, move: PeriodMove, onSaved?: () => void) =>
      change({ intent: [id, version, move], send: (key) => ledgerApi.movePeriod(id, move, { key, version }), stepUp: true, onSaved }),
    askToReopen: (id: string, input: { reason: string; hours: number }, onSaved?: () => void) =>
      change({ intent: [id, 'reopen', input], send: (key) => ledgerApi.askToReopen(id, input, { key }), stepUp: true, onSaved }),
    openAgain: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'open'], send: (key) => ledgerApi.approveReopening(id, { key, version }), stepUp: true, onSaved }),
  }
}

export function useVoucherMutations() {
  const { form, change } = useFinanceWrite('post to the general ledger', VOUCHER_WORDS, useFinanceKeys().ledger)
  return {
    form,
    create: (input: VoucherInput, onSaved?: () => void) =>
      change({ intent: ['create', input], send: (key) => ledgerApi.createVoucher(input, { key }), onSaved }),
    update: ({ id, version }: Ref, input: VoucherInput, onSaved?: () => void) =>
      change({ intent: [id, version, input], send: (key) => ledgerApi.updateVoucher(id, input, { key, version }), onSaved }),
    submit: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'submit'], send: (key) => ledgerApi.submitVoucher(id, { key, version }), onSaved }),
    approve: ({ id, version }: Ref, onSaved?: () => void, seen: SeenTarget | null = null) =>
      change({ intent: [id, version, 'approve', seen], send: (key) => ledgerApi.approveVoucher(id, seen, { key, version }), stepUp: true, onSaved }),
    cancel: ({ id, version }: Ref, reason: string, onSaved?: () => void) =>
      change({ intent: [id, version, 'cancel', reason], send: (key) => ledgerApi.cancelVoucher(id, reason, { key, version }), onSaved }),
    askToReverse: (entryId: string, reason: string, onSaved?: () => void) =>
      change({ intent: [entryId, 'reverse', reason], send: (key) => ledgerApi.askToReverse(entryId, reason, { key }), stepUp: true, onSaved }),
  }
}

export type AccountMutations = ReturnType<typeof useAccountMutations>
export type PeriodMutations = ReturnType<typeof usePeriodMutations>
export type VoucherMutations = ReturnType<typeof useVoucherMutations>
