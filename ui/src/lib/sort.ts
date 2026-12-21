export type SortDir = 'asc' | 'desc'
export interface SortState {
  key: string
  dir: SortDir
}
export type SortValue = string | number | null | undefined

// "Form 2" before "Form 10", and case and accents ignored
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' })

const isBlank = (v: SortValue) => v === null || v === undefined || v === ''

/** Rows ordered by one value; blanks always go last, ties keep their order */
export function sortRows<T>(rows: readonly T[], value: (row: T) => SortValue, dir: SortDir): T[] {
  const sign = dir === 'asc' ? 1 : -1
  return rows
    .map((row) => ({ row, v: value(row) }))
    .sort((x, y) => {
      const a = x.v
      const b = y.v
      if (isBlank(a) || isBlank(b)) return Number(isBlank(a)) - Number(isBlank(b))
      const order = typeof a === 'number' && typeof b === 'number' ? a - b : collator.compare(String(a), String(b))
      return order * sign
    })
    .map((x) => x.row)
}

/** A data source's sort: the sort's key names one of the source's values; unknown keys keep the order */
export function applySort<T>(
  rows: readonly T[],
  sort: SortState | null | undefined,
  values: Readonly<Record<string, ((row: T) => SortValue) | undefined>>,
): T[] {
  const value = sort ? values[sort.key] : undefined
  return sort && value ? sortRows(rows, value, sort.dir) : [...rows]
}

/** A header click: ascending, then descending, then back to the list's own order */
export function nextSort(current: SortState | null | undefined, key: string): SortState | null {
  if (current?.key !== key) return { key, dir: 'asc' }
  return current.dir === 'asc' ? { key, dir: 'desc' } : null
}

const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/**
 * A shown date such as "15 Jan 2023" (and optionally a time such as "10:30 AM")
 * as a timestamp, for records that only keep the formatted text; null when it
 * cannot be read. "Sept" reads as September.
 */
export function dayTimestamp(date: string, clock = ''): number | null {
  const [day, month = '', year] = date.split(' ')
  const [time = '', half] = clock.split(' ')
  const [hours = 0, minutes = 0] = time ? time.split(':').map(Number) : []
  const index = months.indexOf(month.slice(0, 3))
  const hour24 = (hours % 12) + (half?.toUpperCase() === 'PM' ? 12 : 0)
  const stamp = Date.UTC(Number(year), index, Number(day), hour24, minutes)
  return index < 0 || Number.isNaN(stamp) ? null : stamp
}

/** A shown file size such as "245 KB" or "1.2 MB" in bytes; null when it cannot be read */
export function sizeInBytes(text: string): number | null {
  const [amount, unit = ''] = text.split(' ')
  const power = ['B', 'KB', 'MB', 'GB'].indexOf(unit.toUpperCase())
  const bytes = Number(amount) * 1024 ** power
  return power < 0 || Number.isNaN(bytes) ? null : bytes
}
