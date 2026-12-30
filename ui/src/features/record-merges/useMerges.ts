import { useMemo } from 'react'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { useWrite } from '@/components/records/useWrite'
import { wordsFor } from '@/lib/records/failures'
import { paged, rowsOf } from '@/lib/records/paging'
import { scopedQueryKey } from '@/lib/scopedQueryKey'
import { useSignedInUser } from '@/lib/session'
import { mergesApi, type MergeRequest, type MergeStatus } from './mergesApi'

export function useMerges(status: MergeStatus | null) {
  const user = useSignedInUser()
  const list = useInfiniteQuery({
    queryKey: scopedQueryKey(user, 'merge-requests', 'list', status),
    ...paged((cursor, signal) => mergesApi.listMerges(status, cursor, signal)),
  })
  return { list, rows: useMemo(() => rowsOf(list.data), [list.data]) }
}

export function useMergeDecision() {
  const client = useQueryClient()
  const user = useSignedInUser()
  const { save, ...form } = useWrite('Decide a merge')
  const refresh = () => client.invalidateQueries({ queryKey: scopedQueryKey(user, 'merge-requests') })
  const common = { onStale: () => void refresh(), words: wordsFor('request') }
  return {
    form,
    refresh,
    approve: (row: MergeRequest, onSaved: () => void) =>
      save(
        {
          ...common,
          intent: ['approve', row.id],
          send: (key) => mergesApi.approve(row.id, { key }),
          // Records of every kind moved from one student to the other
          settle: () => client.invalidateQueries(),
          fallback: 'The records could not be merged. Try again.',
          stepUp: true,
        },
        onSaved,
      ),
    reject: (row: MergeRequest, note: string, onSaved: () => void) =>
      save(
        {
          ...common,
          intent: ['reject', row.id, note],
          send: (key) => mergesApi.reject(row.id, note, { key }),
          settle: refresh,
          fallback: 'The request could not be refused. Try again.',
        },
        onSaved,
      ),
  }
}
