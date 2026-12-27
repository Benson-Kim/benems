import { useMemo } from 'react'
import { useInfiniteQuery, useQuery, type QueryKey } from '@tanstack/react-query'
import { paged, rowsOf } from '@/lib/records/paging'
import { useSignedInUser } from '@/lib/session'
import { donorsApi } from '../api/donorsApi'
import { donorsKeys } from '../api/keys'
import type { CursorPage } from '../api/types'
import type { ProgrammeKind } from '../model/words'

export function useDonorsKeys() {
  const user = useSignedInUser()
  return useMemo(() => donorsKeys(user), [user])
}

function usePagedList<P extends CursorPage<unknown>>(queryKey: QueryKey, load: (cursor: string | null, signal: AbortSignal) => Promise<P>) {
  const list = useInfiniteQuery({ queryKey, ...paged(load) })
  return { list, rows: useMemo(() => rowsOf<P['items'][number]>(list.data), [list.data]) }
}

export const useDonors = () => usePagedList(useDonorsKeys().list, (cursor, signal) => donorsApi.listDonors(cursor, signal))

export const useDonor = (id: string) =>
  useQuery({ queryKey: useDonorsKeys().one(id), queryFn: ({ signal }) => donorsApi.getDonor(id, signal), enabled: Boolean(id) })

export const useFundedProgrammes = (id: string) =>
  useQuery({ queryKey: useDonorsKeys().programmes(id), queryFn: ({ signal }) => donorsApi.listProgrammes(id, signal) })

export const useProgrammeChoices = (kind: ProgrammeKind) =>
  useQuery({ queryKey: useDonorsKeys().choices(kind), queryFn: ({ signal }) => donorsApi.listChoices(kind, signal) })

export const useSnapshots = (id: string) => usePagedList(useDonorsKeys().snapshots(id), (cursor, signal) => donorsApi.listSnapshots(id, cursor, signal))

export const usePolicies = () => usePagedList(useDonorsKeys().policies, (cursor, signal) => donorsApi.listPolicies(cursor, signal))

export const usePoliciesInForce = () =>
  useQuery({ queryKey: useDonorsKeys().policiesInForce, queryFn: ({ signal }) => donorsApi.listPoliciesInForce(signal) })

export const useConsentingAdults = (id: string) =>
  useQuery({ queryKey: useDonorsKeys().adults(id), queryFn: ({ signal }) => donorsApi.listConsentingAdults(id, signal) })

export const useCards = (id: string) => usePagedList(useDonorsKeys().cards(id), (cursor, signal) => donorsApi.listCards(id, cursor, signal))

export const useDonorOverview = () =>
  useQuery({
    queryKey: useDonorsKeys().overview,
    queryFn: ({ signal }) => donorsApi.getOverview(signal),
    // An adult may take their consent back while this page is open, so it is read again and never shown from an older copy
    gcTime: 0,
    staleTime: 0,
    refetchInterval: 30_000,
    refetchOnWindowFocus: true,
  })

export const useSponsorshipOffers = () => useQuery({ queryKey: useDonorsKeys().offers, queryFn: ({ signal }) => donorsApi.listOffers(signal) })
