import { useMemo } from 'react'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { scholarshipKeys } from '../api/keys'
import { staffApi } from '../api/staffApi'
import type { CycleInput, CycleReceipt, ScholarshipCycle } from '../api/types'
import type { CycleCommand } from '../model/enums'
import { CYCLE_WORDS } from '../model/errors'
import { useWrite, type Write } from './useWrite'

export function useScholarshipCycles() {
  const list = useInfiniteQuery({
    queryKey: scholarshipKeys.cycles,
    queryFn: ({ pageParam, signal }) => staffApi.listCycles(pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  })
  return { list, cycles: useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]) }
}

/** A change to a cycle can open or close applications everywhere, so every scholarship figure is read again. */
export function useCycleMutations() {
  const client = useQueryClient()
  const { save, ...form } = useWrite('change a scholarship cycle')

  const reload = async () => {
    await client.cancelQueries({ queryKey: scholarshipKeys.cycles })
    await client.invalidateQueries({ queryKey: scholarshipKeys.all })
  }
  const change = (write: Pick<Write<CycleReceipt>, 'intent' | 'send' | 'fallback' | 'stepUp'>, onSaved: () => void) =>
    save({ ...write, words: CYCLE_WORDS, settle: reload, onStale: () => void reload() }, onSaved)

  return {
    ...form,
    create: (input: CycleInput, onSaved: () => void) =>
      change({ intent: ['create', input], send: (key) => staffApi.createCycle(input, { key }), fallback: 'The cycle could not be saved. Try again.' }, onSaved),
    update: (cycle: ScholarshipCycle, changes: Partial<CycleInput>, onSaved: () => void) =>
      change(
        {
          intent: ['update', cycle.id, cycle.version, changes],
          send: (key) => staffApi.updateCycle(cycle.id, changes, { key, version: cycle.version }),
          fallback: 'The cycle could not be saved. Try again.',
        },
        onSaved,
      ),
    move: (cycle: ScholarshipCycle, action: CycleCommand, onSaved: () => void) =>
      change(
        {
          intent: ['move', cycle.id, cycle.version, action],
          send: (key) => staffApi.moveCycle(cycle.id, action, { key, version: cycle.version }),
          fallback: 'The cycle could not be changed. Try again.',
          stepUp: true,
        },
        onSaved,
      ),
  }
}
