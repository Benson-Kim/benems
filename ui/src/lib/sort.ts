export type SortDir = 'asc' | 'desc'
export interface SortState {
  key: string
  dir: SortDir
}
export type SortValue = string | number | null | undefined

// "Form 2" before "Form 10", and case and accents ignored
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' })

const isBlank = (v: SortValue) =>
  v === null ||
  v === undefined ||
  (typeof v === 'string' && v.trim() === '') ||
  (typeof v === 'number' && Number.isNaN(v))

/** Rows ordered by one value; blanks always go last, ties keep their order */
export function sortRows<T>(rows: readonly T[], value: (row: T) => SortValue, dir: SortDir): T[] {
  if (rows.length <= 1) return [...rows]
  const sign = dir === 'asc' ? 1 : -1
  return rows
    .map((row) => ({ row, v: value(row) }))
    .sort((x, y) => {
      const a = x.v
      const b = y.v
      if (isBlank(a) || isBlank(b)) return Number(isBlank(a)) - Number(isBlank(b))
      let order: number
      if (typeof a === 'number' && typeof b === 'number') {
        order = a < b ? -1 : a > b ? 1 : 0
      } else if (typeof a === 'number' || typeof b === 'number') {
        // Strict weak ordering across mixed number/string values: numbers before strings
        order = typeof a === 'number' ? -1 : 1
      } else {
        order = collator.compare(String(a).trim(), String(b).trim())
      }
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
  const validDir = sort && (sort.dir === 'asc' || sort.dir === 'desc')
  const value =
    validDir && Object.prototype.hasOwnProperty.call(values, sort.key) ? values[sort.key] : undefined
  return validDir && typeof value === 'function' ? sortRows(rows, value, sort.dir) : [...rows]
}

/** A header click: ascending, then descending, then back to the list's own order */
export function nextSort(current: SortState | null | undefined, key: string): SortState | null {
  if (current?.key !== key) return { key, dir: 'asc' }
  return current.dir === 'asc' ? { key, dir: 'desc' } : null
}

const monthIndex: Readonly<Record<string, number>> = {
  jan: 0,
  january: 0,
  feb: 1,
  february: 1,
  mar: 2,
  march: 2,
  apr: 3,
  april: 3,
  may: 4,
  jun: 5,
  june: 5,
  jul: 6,
  july: 6,
  aug: 7,
  august: 7,
  sep: 8,
  sept: 8,
  september: 8,
  oct: 9,
  october: 9,
  nov: 10,
  november: 10,
  dec: 11,
  december: 11,
}

/**
 * A shown date such as "15 Jan 2023" (and optionally a time such as "10:30 AM", "10:30AM" or "14:30")
 * as a timestamp, for records that only keep the formatted text; null when it
 * cannot be read. "Sept" reads as September.
 */
export function dayTimestamp(date: string, clock = ''): number | null {
  const dateParts = date.trim().split(/\s+/)
  if (dateParts.length !== 3) return null
  const [day, month, year] = dateParts
  if (!/^\d{1,2}$/.test(day) || !/^[a-z]{3,}$/i.test(month) || !/^\d{4}$/.test(year)) return null
  const dayNum = Number(day)
  const yearNum = Number(year)
  const monthKey = month.toLowerCase()
  const index = Object.prototype.hasOwnProperty.call(monthIndex, monthKey) ? monthIndex[monthKey] : -1
  if (index < 0) return null
  const dateCheck = new Date(Date.UTC(yearNum, index, dayNum))
  if (
    dateCheck.getUTCFullYear() !== yearNum ||
    dateCheck.getUTCMonth() !== index ||
    dateCheck.getUTCDate() !== dayNum
  ) {
    return null
  }
  let validHour = 0
  let validMin = 0
  const trimmedClock = clock.trim()
  if (trimmedClock) {
    const clockMatch = /^(\d{1,2}):(\d{2})(?:\s*(AM|PM))?$/i.exec(trimmedClock)
    if (clockMatch) {
      const hours = Number(clockMatch[1])
      const minutes = Number(clockMatch[2])
      const meridiem = clockMatch[3]?.toUpperCase()
      if (meridiem === 'AM' || meridiem === 'PM') {
        if (hours >= 1 && hours <= 12 && minutes >= 0 && minutes <= 59) {
          validHour = (hours % 12) + (meridiem === 'PM' ? 12 : 0)
          validMin = minutes
        }
      } else if (hours >= 0 && hours <= 23 && minutes >= 0 && minutes <= 59) {
        validHour = hours
        validMin = minutes
      }
    }
  }
  return Date.UTC(yearNum, index, dayNum, validHour, validMin)
}

/** A shown file size such as "245 KB" or "1.2 MB" in bytes; null when it cannot be read */
export function sizeInBytes(text: string): number | null {
  const match = /^\s*(\d+(?:\.\d+)?)\s*(B|KB|MB|GB)\s*$/i.exec(text)
  if (!match) return null
  const power = ['B', 'KB', 'MB', 'GB'].indexOf(match[2].toUpperCase())
  const bytes = Number(match[1]) * 1024 ** power
  return Number.isFinite(bytes) ? bytes : null
}

const gradeLetters = ['A', 'B', 'C', 'D', 'E', 'F']

/**
 * A letter grade such as "B+" or "B- (72%)" as a numeric rank (0 = A+, 1 = A,
 * 2 = A-, 3 = B+, ...) so "+" sorts above plain and plain above "-"; optional
 * parenthesized percentage breaks ties within the same letter grade. Returns
 * null when it cannot be read.
 */
export function gradeRank(text: string): number | null {
  const match = /^\s*([A-F])\s*([+-])?(?:\s*(?:\(\s*(\d+(?:\.\d+)?)\s*%\s*\))?(?:\s|$))/i.exec(text)
  if (!match) return null
  const base = gradeLetters.indexOf(match[1].toUpperCase())
  if (base < 0) return null
  const mod = match[2] === '+' ? 0 : match[2] === '-' ? 2 : 1
  const rank = base * 3 + mod
  if (match[3] !== undefined) {
    const pct = Math.min(100, Math.max(0, Number(match[3])))
    if (Number.isFinite(pct)) return rank + (100 - pct) / 1000
  }
  return rank
}
