import { useMemo } from 'react'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { useWrite } from '@/components/records/useWrite'
import { wordsFor } from '@/lib/records/failures'
import { paged, rowsOf } from '@/lib/records/paging'
import { scopedQueryKey } from '@/lib/scopedQueryKey'
import { useSignedInUser } from '@/lib/session'
import { majorityApi } from '../api/majorityApi'
import type { ConsentInput, InviteInput, MajorityCase, VerifyInput } from '../api/types'
import type { MajorityStatus } from '../model/words'

function useMajorityKeys() {
  const user = useSignedInUser()
  return useMemo(() => {
    const under = (...parts: unknown[]) => scopedQueryKey(user, 'majority-transitions', ...parts)
    return { all: under(), list: (status: MajorityStatus | null) => under('list', status), consent: under('own-consent') }
  }, [user])
}

export function useMajorityCases(status: MajorityStatus | null) {
  const list = useInfiniteQuery({
    queryKey: useMajorityKeys().list(status),
    ...paged((cursor, signal) => majorityApi.listCases(status, cursor, signal)),
  })
  return { list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

export function useMajorityMutations() {
  const client = useQueryClient()
  const { all } = useMajorityKeys()
  const { save, ...form } = useWrite('Help someone take over their own record')
  const words = wordsFor('case')
  const refresh = () => client.invalidateQueries({ queryKey: all })
  const common = { settle: refresh, onStale: () => void refresh(), words, stepUp: true }
  return {
    form,
    verify: (row: MajorityCase, input: VerifyInput, onSaved: () => void) =>
      save(
        {
          ...common,
          intent: ['verify', row.id, row.version, input],
          send: (key) => majorityApi.verify(row.id, input, { key, version: row.version }),
          fallback: 'The birth date could not be confirmed. Try again.',
        },
        onSaved,
      ),
    invite: (row: MajorityCase, input: InviteInput, onSaved: () => void) =>
      save(
        {
          ...common,
          intent: ['invite', row.id, row.version, input],
          send: (key) => majorityApi.invite(row.id, input, { key, version: row.version }),
          fallback: 'The invitation could not be sent. Try again.',
        },
        onSaved,
      ),
  }
}

export const useOwnConsent = () => useQuery({ queryKey: useMajorityKeys().consent, queryFn: ({ signal }) => majorityApi.getOwnConsent(signal) })

export function useGiveConsent() {
  const client = useQueryClient()
  const { consent } = useMajorityKeys()
  const { save, ...form } = useWrite('Give consent')
  const refresh = () => client.invalidateQueries({ queryKey: consent })
  const give = (input: ConsentInput) =>
    save({
      intent: [input],
      send: (key) => majorityApi.giveConsent(input, { key }),
      settle: async () => {
        // The answers are saved even when the record cannot be read yet
        await majorityApi.findOwnRecord().catch(() => undefined)
        await client.invalidateQueries()
      },
      onStale: () => void refresh(),
      fallback: 'Your answers could not be saved. Try again.',
      words: wordsFor('request'),
    })
  return { form, give }
}
