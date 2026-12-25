import { useMemo } from 'react'
import { useSignedInUser } from '@/lib/session'
import { missionsKeys } from '../api/keys'

export function useMissionsKeys() {
  const { sessionEpoch } = useSignedInUser()
  return useMemo(() => missionsKeys(sessionEpoch), [sessionEpoch])
}
