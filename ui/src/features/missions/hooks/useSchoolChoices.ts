import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useSettled } from '@/components/records/useLinkFilters'
import { missionsApi } from '../api/missionsApi'
import { useMissionsKeys } from './useMissionsKeys'

/** Schools a visit or a count can name. A long list is searched on the server instead of being read whole. */
export function useSchoolChoices(enabled = true) {
  const keys = useMissionsKeys()
  const [search, setSearch] = useState('')
  const settled = useSettled(search.trim())
  const { data, isLoading, isError } = useQuery({
    queryKey: keys.schools(settled),
    queryFn: ({ signal }) => missionsApi.listSchools(settled, signal),
    placeholderData: keepPreviousData,
    enabled,
  })
  return { search, setSearch, schools: data?.items ?? [], isPartial: Boolean(data?.next_cursor), isLoading, isError }
}

export type SchoolChoiceList = ReturnType<typeof useSchoolChoices>
