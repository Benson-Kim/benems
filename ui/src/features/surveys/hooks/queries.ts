import { useMemo } from 'react'
import { keepPreviousData, useInfiniteQuery, useQuery, type QueryKey } from '@tanstack/react-query'
import { paged, rowsOf } from '@/lib/records/paging'
import { surveysApi } from '../api/surveysApi'
import type { CursorPage, Place, StoredFileList } from '../api/types'
import { useSurveysKeys } from './useSurveysKeys'

const FILE_CHECK_MS = 3000

function usePagedList<T>(queryKey: QueryKey, load: (cursor: string | null, signal: AbortSignal) => Promise<CursorPage<T>>, enabled = true) {
  const list = useInfiniteQuery({ queryKey, ...paged(load), enabled, placeholderData: keepPreviousData })
  return { list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

export const useBankItems = (query: { kind: string; archived: boolean }) =>
  usePagedList(useSurveysKeys().bank(query), (cursor, signal) => surveysApi.listBankItems(query, cursor, signal))

export const useBankVersions = (id: string) => usePagedList(useSurveysKeys().bankVersions(id), (cursor, signal) => surveysApi.listBankVersions(id, cursor, signal))

export const useFigures = () => useQuery({ queryKey: useSurveysKeys().figures, queryFn: ({ signal }) => surveysApi.listFigures(signal) })

export const useInstruments = (enabled = true) => usePagedList(useSurveysKeys().instruments, (cursor, signal) => surveysApi.listInstruments(cursor, signal), enabled)

export const useInstrument = (id: string) => useQuery({ queryKey: useSurveysKeys().instrument(id), queryFn: ({ signal }) => surveysApi.getInstrument(id, signal) })

export const useVersion = (instrument: { id: string; version: number }, versionId: string) =>
  useQuery({ queryKey: useSurveysKeys().version(versionId, instrument.version), queryFn: ({ signal }) => surveysApi.getVersion(instrument.id, versionId, signal) })

export const useCampaigns = (status: string) => usePagedList(useSurveysKeys().campaigns(status), (cursor, signal) => surveysApi.listCampaigns(status, cursor, signal))

export const useCampaign = (id: string) => useQuery({ queryKey: useSurveysKeys().campaign(id), queryFn: ({ signal }) => surveysApi.getCampaign(id, signal) })

/** How many people a campaign would go to if it opened now. */
export const useAudience = (id: string, enabled: boolean) =>
  useQuery({ queryKey: useSurveysKeys().audience(id), queryFn: ({ signal }) => surveysApi.countAudience(id, signal), enabled })

export const useResults = (id: string, enabled: boolean) =>
  useQuery({ queryKey: useSurveysKeys().results(id), queryFn: ({ signal }) => surveysApi.getResults(id, signal), enabled })

export const useAnswerSets = (campaignId: string, enabled: boolean) =>
  usePagedList(useSurveysKeys().answerSets(campaignId), (cursor, signal) => surveysApi.listAnswerSets(campaignId, cursor, signal), enabled)

export const useAnswerSet = (id: string) => useQuery({ queryKey: useSurveysKeys().answerSet(id), queryFn: ({ signal }) => surveysApi.getAnswerSet(id, signal) })

export const useRemarks = (id: string) => usePagedList(useSurveysKeys().remarks(id), (cursor, signal) => surveysApi.listRemarks(id, cursor, signal))

const PLACES_WITH_GRADUATES = ['ORGANIZATION', 'SCHOOL', 'GRADUATE']
const withGraduates = (places: Place[]) => places.filter(({ type }) => PLACES_WITH_GRADUATES.includes(type))

/** Where the person signed in has access. `toSendTo` leaves out places without graduates of their own, such as an event. */
export const usePlaces = (toSendTo = false) =>
  useQuery({ queryKey: useSurveysKeys().places, queryFn: ({ signal }) => surveysApi.listPlaces(signal), select: toSendTo ? withGraduates : undefined })

export const useOwnSurveys = () => usePagedList(useSurveysKeys().ownList, (cursor, signal) => surveysApi.listOwnSurveys(cursor, signal))

/** Read once and dropped on leaving: the page keeps what is typed itself, and answers do not linger in the cache. */
export const useOwnSurvey = (id: string) =>
  useQuery({ queryKey: useSurveysKeys().ownSurvey(id), queryFn: ({ signal }) => surveysApi.getOwnSurvey(id, signal), staleTime: Infinity, gcTime: 0, refetchOnReconnect: false })

const isBeingChecked = (files: StoredFileList | undefined) => files?.some(({ status }) => status === 'queued' || status === 'processing') ?? false

export const useOwnFiles = (surveyId: string, enabled: boolean) =>
  useQuery({
    queryKey: useSurveysKeys().ownFiles(surveyId),
    queryFn: ({ signal }) => surveysApi.listOwnFiles(surveyId, signal),
    enabled,
    refetchInterval: ({ state }) => (isBeingChecked(state.data) ? FILE_CHECK_MS : false),
  })
