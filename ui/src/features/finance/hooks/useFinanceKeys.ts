import { useMemo } from 'react'
import { useSignedInUser } from '@/lib/session'
import { financeKeys } from '../api/keys'

/** The cache keys of the person signed in now. */
export function useFinanceKeys() {
  const { sessionEpoch } = useSignedInUser()
  return useMemo(() => financeKeys(sessionEpoch), [sessionEpoch])
}
