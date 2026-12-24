import { useQuery } from '@tanstack/react-query'
import { teamsApi } from '../api/teamsApi'
import { useTeamsKeys } from './useTeamsKeys'

/** The signed-in person's own place on the team, or null when they have none. */
export function useMyTeamMember() {
  const keys = useTeamsKeys()
  return useQuery({ queryKey: keys.me, queryFn: ({ signal }) => teamsApi.getMyMember(signal) })
}
