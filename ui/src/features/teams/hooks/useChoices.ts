import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { teamsApi } from '../api/teamsApi'
import type { PlaceKind } from '../api/types'
import { useSettled } from './useLinkFilters'
import { useTeamsKeys } from './useTeamsKeys'

/**
 * Members who can be given work. A long list is searched on the server instead of being read whole, and nothing is
 * read until `load` is called: each member listed counts towards the person's hourly reading budget, which opening
 * a task or a page should not use up.
 */
export function useMemberChoices() {
  const keys = useTeamsKeys()
  const [isWanted, setIsWanted] = useState(false)
  const [search, setSearch] = useState('')
  const settled = useSettled(search.trim())
  const { data, isLoading, isError } = useQuery({
    queryKey: keys.memberChoices(settled),
    queryFn: ({ signal }) => teamsApi.listMemberChoices(settled, signal),
    enabled: isWanted,
    placeholderData: keepPreviousData,
  })
  return {
    search,
    setSearch,
    load: () => setIsWanted(true),
    members: data?.members ?? [],
    isPartial: data?.isPartial === true,
    isLoading,
    isError,
  }
}

export type MemberChoiceList = ReturnType<typeof useMemberChoices>

/** The places a duty or task can be filed under. `kind` is null when the form needs none. */
export function usePlaces(kind: PlaceKind | null, eventId: string | null = null) {
  const keys = useTeamsKeys()
  const { data, isLoading, isError } = useQuery({
    queryKey: keys.places(kind ?? 'EVENT', eventId),
    queryFn: ({ signal }) => teamsApi.listPlaces(kind ?? 'EVENT', eventId, signal),
    enabled: kind !== null,
  })
  return { places: data?.places ?? [], isPartial: data?.isPartial === true, isLoading, isError }
}
