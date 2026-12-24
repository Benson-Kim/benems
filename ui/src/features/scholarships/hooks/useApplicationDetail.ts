import { useQuery } from '@tanstack/react-query'
import { scholarshipKeys } from '../api/keys'
import { staffApi } from '../api/staffApi'

/** One case with everything the viewer may see of it. Parts the server would refuse are never asked for. */
export function useApplicationDetail(id: string) {
  const detail = useQuery({ queryKey: scholarshipKeys.detail(id), queryFn: ({ signal }) => staffApi.getApplication(id, signal) })
  const viewer = detail.data?.viewer
  const awardId = detail.data?.award?.id ?? ''
  const assignments = useQuery({
    queryKey: scholarshipKeys.assignments(id),
    queryFn: ({ signal }) => staffApi.listAssignments(id, signal),
    enabled: viewer?.can_manage === true,
  })
  const decisions = useQuery({
    queryKey: scholarshipKeys.decisions(id),
    queryFn: ({ signal }) => staffApi.listDecisions(id, signal),
    enabled: viewer?.can_view_decisions === true,
  })
  const award = useQuery({
    queryKey: scholarshipKeys.award(id, awardId),
    queryFn: ({ signal }) => staffApi.getAward(awardId, signal),
    enabled: awardId !== '',
  })
  return { detail, assignments, decisions, award }
}
