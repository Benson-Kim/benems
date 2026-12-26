import { useQuery } from '@tanstack/react-query'
import { financeApi } from '../api/financeApi'
import { useAllocations } from './useAllocations'
import { useFinanceKeys } from './useFinanceKeys'

function useLines(eventId: string, archived: boolean, enabled: boolean) {
  const keys = useFinanceKeys()
  return useQuery({ queryKey: keys.lines(eventId, archived), queryFn: ({ signal }) => financeApi.listLines(eventId, archived, signal), enabled })
}

function useRecords(eventId: string, archived: boolean, enabled: boolean) {
  const keys = useFinanceKeys()
  return useQuery({ queryKey: keys.records(eventId, archived), queryFn: ({ signal }) => financeApi.listRecords(eventId, archived, signal), enabled })
}

/** The current budget of one event with the allocations that count towards it, and its archive once somebody opens it. */
export function useEventBudget(eventId: string, { archived, enabled }: { archived: boolean; enabled: boolean }) {
  const lines = useLines(eventId, false, enabled)
  const records = useRecords(eventId, false, enabled)
  const allocations = useAllocations(eventId, { archived: false, enabled })
  const oldLines = useLines(eventId, true, enabled && archived)
  const oldRecords = useRecords(eventId, true, enabled && archived)
  return { lines, records, allocations, oldLines, oldRecords }
}

/** The lines something can be charged to. */
export const useBudgetLines = (eventId: string, enabled: boolean) => useLines(eventId, false, enabled)
