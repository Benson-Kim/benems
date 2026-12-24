import type { ServerExport } from './exportsApi'

const FIRST_MS = 5_000
const LONGEST_MS = 30_000
/** About twenty minutes of looking at a list that never changes. */
export const MAX_LOOKS = 40

type Row = Pick<ServerExport, 'id' | 'status'>

export interface ListState {
  rows: readonly Row[]
  /** When the list last arrived, which tells one look from the next. */
  updatedAt: number
  failing: boolean
}

const isBeingWritten = (row: Row) => row.status === 'queued' || row.status === 'processing'
export const isUnfinished = (row: Row) => isBeingWritten(row) || row.status === 'awaiting_approval'

/**
 * How soon to look again: often at first while the server writes a file, now and then while a person
 * decides, and never once a look fails or the same exports have been waiting too long. Any change to
 * them starts the count again. Asking twice about the same list gives the same answer.
 */
export function createExportPolling() {
  let waitingFor = ''
  let seen = 0
  let looks = 0

  return {
    next({ rows, updatedAt, failing }: ListState): number | false {
      if (failing) return false
      const unfinished = rows.filter(isUnfinished)
      if (unfinished.length === 0) return false
      const key = unfinished.map((r) => `${r.id}:${r.status}`).join()
      if (key !== waitingFor) {
        waitingFor = key
        looks = 0
      } else if (updatedAt !== seen) {
        looks += 1
      }
      seen = updatedAt
      if (looks >= MAX_LOOKS) return false
      return unfinished.some(isBeingWritten) ? Math.min(FIRST_MS * 2 ** looks, LONGEST_MS) : LONGEST_MS
    },
    restart() {
      waitingFor = ''
    },
  }
}
