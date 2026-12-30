import { apiBaseUrl } from '@/lib/apiMode'
import { createTransport, segment, withQuery } from '@/lib/records/transport'
import type { CursorPage, WriteOptions } from '@/lib/records/types'

export const MERGE_STATUSES = ['pending', 'approved', 'rejected', 'lapsed'] as const
export type MergeStatus = (typeof MERGE_STATUSES)[number]

export interface MergeParty {
  id: string
  kh_code: string
  full_name: string
  version: number
  /** A graduate's account is linked, and moves to the record that is kept. */
  has_account: boolean
}

export interface MergeRequest {
  id: string
  status: MergeStatus
  /** The duplicate, which is closed by the merge. */
  source: MergeParty
  target: MergeParty
  source_version: number
  target_version: number
  /** A record changed since the request, so it can only be refused or asked for again. */
  is_stale: boolean
  reason: string
  requested_by_id: string
  requested_by_name: string
  decided_by_id: string | null
  decision_note: string
  created_at: string
  decided_at: string | null
}

const PAGE_SIZE = 25

export function createMergesApi(baseUrl: string) {
  const { read, create } = createTransport(baseUrl)
  const decide = (id: string, step: string, note: string, options: WriteOptions) =>
    create<MergeRequest>(`/beneficiary-merge-requests/${segment(id)}/${step}`, { note }, options)
  return {
    listMerges: (status: MergeStatus | null, cursor: string | null, signal?: AbortSignal) =>
      read<CursorPage<MergeRequest>>(withQuery('/beneficiary-merge-requests', { status, limit: PAGE_SIZE, cursor }), signal),
    approve: (id: string, options: WriteOptions) => decide(id, 'approve', '', options),
    reject: (id: string, note: string, options: WriteOptions) => decide(id, 'reject', note, options),
  }
}

export const mergesApi = createMergesApi(apiBaseUrl)
