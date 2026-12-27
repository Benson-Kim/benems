import { useMemo } from 'react'
import type { Scope } from '../api/types'
import { usePlaces } from './queries'

/** The place chosen, or the only one there is. */
export function useChosenPlace(chosen: Scope | null, toSendTo = false): Scope | null {
  const { data: places } = usePlaces(toSendTo)
  return useMemo(() => {
    if (chosen) return chosen
    const only = places?.length === 1 ? places[0] : places?.find(({ type }) => type === 'ORGANIZATION')
    return only ? { scope_type: only.type, scope_id: only.id || null } : null
  }, [chosen, places])
}
