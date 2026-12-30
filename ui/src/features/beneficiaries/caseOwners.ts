import { useQuery } from '@tanstack/react-query'
import { isServerApiMode } from '@/lib/apiMode'
import { serverRequest } from '@/lib/apiClient'
import { caseOwnerChoices, useTeamMembers } from '@/lib/teamMembers'

export const caseOwnersKey = ['case-owners'] as const

export const loadCaseOwners = async (signal?: AbortSignal): Promise<string[]> => (await serverRequest<{ names: string[] }>('/case-owners', { signal })).names

const withKept = (names: readonly string[], keep: string) => (keep && !names.includes(keep) ? [...names, keep].sort((a, b) => a.localeCompare(b)) : [...names])

/** Whose name a case can be given to. `keep` is the present owner, who stays a choice after leaving the team. */
export function useCaseOwners(keep = '', isWanted = true) {
  useTeamMembers()
  const { data, isError, isFetching, refetch } = useQuery({
    queryKey: caseOwnersKey,
    queryFn: ({ signal }) => loadCaseOwners(signal),
    enabled: isServerApiMode && isWanted,
  })
  return {
    names: isServerApiMode ? withKept(data ?? [], keep) : caseOwnerChoices(keep),
    isLoading: isServerApiMode && !data && isFetching,
    failed: isError && !data,
    retry: () => void refetch(),
  }
}
