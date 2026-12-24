import { useMemo } from 'react'
import { useSignedInUser } from '@/lib/session'
import { teamsKeys } from '../api/keys'

/** The cache keys of the person signed in now. */
export function useTeamsKeys() {
  const { sessionEpoch } = useSignedInUser()
  return useMemo(() => teamsKeys(sessionEpoch), [sessionEpoch])
}
