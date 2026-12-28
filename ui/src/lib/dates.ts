/** The organization works on East Africa Time, so timestamps and "today" for its records use it. */
export const orgTimeZone = 'Africa/Nairobi'

// Calendar dates carry no time, so they are formatted in UTC where they were parsed and never shift a day
const dateFormat = new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' })
const timestampDateFormat = new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: orgTimeZone })
const orgIsoFormat = new Intl.DateTimeFormat('en-CA', { year: 'numeric', month: '2-digit', day: '2-digit', timeZone: orgTimeZone })

/** Today's date on the organization's calendar, as "YYYY-MM-DD", whatever the computer's own time zone. */
export function orgTodayIso(now: Date = new Date()): string {
  const parts = Object.fromEntries(orgIsoFormat.formatToParts(now).map((p) => [p.type, p.value]))
  return `${parts.year}-${parts.month}-${parts.day}`
}

const utcDate = (year: number, month: number, day: number) => {
  const d = new Date(0)
  d.setUTCFullYear(year, month, day)
  return d
}

export const formatDate = (iso: string) => {
  if (!iso) return ''
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) {
    const p = partsOfIso(iso)
    return p ? dateFormat.format(utcDate(p.year, p.month, p.day)) : iso
  }
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : timestampDateFormat.format(d)
}

const monthFormat = new Intl.DateTimeFormat('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })

/** "2026-12-28" → "December 2026". */
export const formatMonth = (iso: string) => {
  const p = partsOfIso(iso)
  return p ? monthFormat.format(utcDate(p.year, p.month, p.day)) : iso
}

export const undatedThenNewest = (a: string | null, b: string | null) => (b ?? '9999').localeCompare(a ?? '9999')

export function formatDaysAgo(days: number) {
  if (!Number.isFinite(days)) return 'today'
  const whole = Math.max(0, Math.floor(days))
  if (whole === 0) return 'today'
  return whole === 1 ? '1 day ago' : `${whole} days ago`
}

const dateTimeFormat = new Intl.DateTimeFormat('en-GB', {
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  timeZone: orgTimeZone,
})

export const formatDateTime = (iso: string) => {
  if (!iso) return ''
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : `${dateTimeFormat.format(d)} EAT`
}

// Calendar dates as ISO "YYYY-MM-DD" strings, worked out in UTC so a time zone never
// shifts the day. Used by DateField and Calendar.

const pad = (n: number) => String(n).padStart(2, '0')
const padYear = (y: number) => String(y).padStart(4, '0')

export const isoOf = (year: number, month: number, day: number) => `${padYear(year)}-${pad(month + 1)}-${pad(day)}`

/** Today on this computer's own calendar; orgTodayIso gives the organization's date. */
export function localTodayIso() {
  const now = new Date()
  return isoOf(now.getFullYear(), now.getMonth(), now.getDate())
}

/** Year, zero-based month and day of an ISO date, or null when it is not a real date. */
export function partsOfIso(iso: string): { year: number; month: number; day: number } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso)
  if (!m) return null
  const [year, month, day] = [Number(m[1]), Number(m[2]) - 1, Number(m[3])]
  if (year < 1) return null
  const check = utcDate(year, month, day)
  if (check.getUTCFullYear() !== year || check.getUTCMonth() !== month || check.getUTCDate() !== day) return null
  return { year, month, day }
}

/** "2025-04-15" → "15 / 04 / 2025", the typed form; "" for anything else. */
export function maskOfIso(iso: string): string {
  const p = partsOfIso(iso)
  return p ? `${pad(p.day)} / ${pad(p.month + 1)} / ${padYear(p.year)}` : ''
}

/** "15 / 04 / 2025" → "2025-04-15"; null until the text is a complete, real date. */
export function isoOfMask(text: string): string | null {
  const m = /^(\d{2}) \/ (\d{2}) \/ (\d{4})$/.exec(text)
  if (!m) return null
  const iso = `${m[3]}-${m[2]}-${m[1]}`
  return partsOfIso(iso) ? iso : null
}

const monthIndex: Record<string, number> = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 }

/** A shown date such as "15 Apr 2025" or "2 May 2025" → ISO; undefined when it is not one. */
export function isoOfDisplay(text: string): string | undefined {
  const m = /^(\d{1,2}) ([A-Za-z]{3})[a-z]* (\d{4})$/.exec(text.trim())
  const key = m ? m[2].toLowerCase() : ''
  const month = m && Object.prototype.hasOwnProperty.call(monthIndex, key) ? monthIndex[key] : undefined
  if (!m || month === undefined) return undefined
  const iso = isoOf(Number(m[3]), month, Number(m[1]))
  return partsOfIso(iso) ? iso : undefined
}

export const daysInMonth = (year: number, month: number) => utcDate(year, month + 1, 0).getUTCDate()

/** 0 = Sunday. */
export const weekdayOf = (year: number, month: number, day: number) => utcDate(year, month, day).getUTCDay()

/** Moves an ISO date by a number of days. */
export function addDays(iso: string, days: number): string {
  const p = partsOfIso(iso)
  if (!p || !Number.isFinite(days)) return iso
  const d = utcDate(p.year, p.month, p.day + Math.trunc(days))
  if (Number.isNaN(d.getTime()) || d.getUTCFullYear() < 1 || d.getUTCFullYear() > 9999) return iso
  return isoOf(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate())
}
