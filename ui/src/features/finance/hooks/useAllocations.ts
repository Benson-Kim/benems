import { useQuery } from '@tanstack/react-query'
import { useAskedSearch } from '@/lib/useAskedSearch'
import { financeApi } from '../api/financeApi'
import type { AllocationInput, Choice, Ref } from '../api/types'
import { ALLOCATION_WORDS } from '../model/errors'
import { studentSearchProblem } from '../model/validation'
import { useFinanceKeys } from './useFinanceKeys'
import { useFinanceWrite } from './useFinanceWrite'

export function useAllocations(eventId: string, { archived, enabled }: { archived: boolean; enabled: boolean }) {
  const keys = useFinanceKeys()
  return useQuery({
    queryKey: keys.allocations(eventId, archived),
    queryFn: ({ signal }) => financeApi.listAllocations(eventId, archived, signal),
    enabled,
  })
}

/** A payment changes a pool as well as the event, so every finance list is read again. */
export function useAllocationMutations(eventId: string) {
  const { form, change } = useFinanceWrite('change this allocation', ALLOCATION_WORDS, useFinanceKeys().all)
  return {
    form,
    create: (input: AllocationInput, onSaved?: () => void) =>
      change({ intent: ['create', input], send: (key) => financeApi.createAllocation(eventId, input, { key }), onSaved }),
    update: ({ id, version }: Ref, changes: Partial<AllocationInput>, onSaved?: () => void) =>
      change({ intent: [id, version, 'update', changes], send: (key) => financeApi.updateAllocation(id, changes, { key, version }), onSaved }),
    approve: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'approve'], send: (key) => financeApi.approveAllocation(id, { key, version }), stepUp: true, onSaved }),
    sendBack: ({ id, version }: Ref, reason: string, onSaved?: () => void) =>
      change({ intent: [id, version, 'send-back', reason], send: (key) => financeApi.withdrawApproval(id, reason, { key, version }), stepUp: true, onSaved }),
    pay: ({ id, version }: Ref, input: { fund_pool_id: string; reference: string }, onSaved?: () => void) =>
      change({ intent: [id, version, 'pay', input], send: (key) => financeApi.disburseAllocation(id, input, { key, version }), stepUp: true, onSaved }),
    archive: ({ id, version }: Ref, reason: string, onSaved?: () => void) =>
      change({ intent: [id, version, 'archive', reason], send: (key) => financeApi.archiveAllocation(id, reason, { key, version }), onSaved }),
    restore: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'restore'], send: (key) => financeApi.restoreAllocation(id, { key, version }), onSaved }),
    remove: ({ id, version }: Ref, onSaved?: () => void) =>
      change({ intent: [id, version, 'delete'], send: (key) => financeApi.deleteAllocation(id, { key, version }), stepUp: true, onSaved }),
  }
}

/** Not kept in the query cache: a refresh of the finance pages would repeat the search, and each one is recorded and counted. */
export const useStudentSearch = (eventId: string) =>
  useAskedSearch<Choice>({
    send: async (search) => (await financeApi.listStudentChoices(eventId, search)).choices,
    problemOf: studentSearchProblem,
    fallback: 'The search could not be made. Try again.',
  })

export function useSchoolChoices(enabled: boolean) {
  const keys = useFinanceKeys()
  return useQuery({ queryKey: keys.schools, queryFn: ({ signal }) => financeApi.listSchoolChoices(signal), enabled, retry: false })
}
