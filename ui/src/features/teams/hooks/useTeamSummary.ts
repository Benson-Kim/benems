import { useQuery } from '@tanstack/react-query'
import { teamsApi } from '../api/teamsApi'
import { useTeamsKeys } from './useTeamsKeys'

export function useTeamSummary() {
  const keys = useTeamsKeys()
  return useQuery({ queryKey: keys.summary, queryFn: ({ signal }) => teamsApi.getSummary(signal) })
}
