import type { ServerExport } from '@/lib/exportsApi'

const POLL_MS = 5_000
const DECISION_POLL_MS = 30_000

/** How soon to look again: often while the server writes a file, now and then while a person decides. */
export function nextLook(rows: readonly Pick<ServerExport, 'status'>[]): number | false {
  if (rows.some((r) => r.status === 'queued' || r.status === 'processing')) return POLL_MS
  return rows.some((r) => r.status === 'awaiting_approval') ? DECISION_POLL_MS : false
}
