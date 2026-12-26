import { useMemo } from 'react'
import { useSignedInUser } from '@/lib/session'
import { surveysKeys } from '../api/keys'

/** The cache keys of the person signed in now. */
export function useSurveysKeys() {
  const { sessionEpoch } = useSignedInUser()
  return useMemo(() => surveysKeys(sessionEpoch), [sessionEpoch])
}
