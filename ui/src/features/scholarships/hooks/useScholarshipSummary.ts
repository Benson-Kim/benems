import { useQuery } from '@tanstack/react-query'
import { scholarshipKeys } from '../api/keys'
import { staffApi } from '../api/staffApi'

export const useScholarshipSummary = () =>
  useQuery({ queryKey: scholarshipKeys.summary, queryFn: ({ signal }) => staffApi.getSummary(signal) })
