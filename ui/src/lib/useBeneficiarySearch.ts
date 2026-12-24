import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { isServerApiMode } from './apiMode'
import { beneficiaryStore, type BeneficiaryStage } from './beneficiaryList'
import { searchServerBeneficiaries } from '@/features/beneficiaries/serverBeneficiaries'

const MIN_LENGTH = 2
const PAUSE_MS = 300

/** Matches from the whole server, not only the records this browser has loaded. Empty outside api mode. */
export function useBeneficiarySearch(text: string, stage?: BeneficiaryStage) {
  const term = text.trim()
  const [settled, setSettled] = useState(term)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(term), PAUSE_MS)
    return () => clearTimeout(timer)
  }, [term])
  const enabled = isServerApiMode && term.length >= MIN_LENGTH
  const { data, isError, error, isFetching } = useQuery({
    queryKey: ['beneficiary-search', settled, stage],
    queryFn: async ({ signal }) => {
      const matches = await searchServerBeneficiaries(settled, stage, signal)
      beneficiaryStore.remember(matches)
      return matches
    },
    enabled: enabled && settled.length >= MIN_LENGTH,
  })
  const current = enabled && settled === term
  return {
    matches: current ? (data ?? []) : [],
    searching: enabled && (settled !== term || isFetching),
    error: current && isError ? error : null,
    asked: enabled,
  }
}
