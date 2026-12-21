const dateFormat = new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' })

export const todayIso = () => new Date().toISOString().slice(0, 10)

export const formatDate = (iso: string) => dateFormat.format(new Date(iso))

export const undatedThenNewest = (a: string | null, b: string | null) => (b ?? '9999').localeCompare(a ?? '9999')

export function formatDaysAgo(days: number) {
  if (days === 0) return 'today'
  return days === 1 ? '1 day ago' : `${days} days ago`
}

const dateTimeFormat = new Intl.DateTimeFormat('en-GB', {
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  timeZone: 'UTC',
  timeZoneName: 'short',
})

export const formatDateTime = (iso: string) => dateTimeFormat.format(new Date(iso))

// Calendar dates as ISO "YYYY-MM-DD" strings, worked out in UTC so a time zone never
// shifts the day. Used by DateField and Calendar.

const pad = (n: number) => String(n).padStart(2, '0')

export const isoOf = (year: number, month: number, day: number) => `${year}-${pad(month + 1)}-${pad(day)}`

/** Today on this computer's own calendar (todayIso above is the UTC date). */
export function localTodayIso() {
  const now = new Date()
  return isoOf(now.getFullYear(), now.getMonth(), now.getDate())
}

/** Year, zero-based month and day of an ISO date, or null when it is not a real date. */
export function partsOfIso(iso: string): { year: number; month: number; day: number } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso)
  if (!m) return null
  const [year, month, day] = [Number(m[1]), Number(m[2]) - 1, Number(m[3])]
  const check = new Date(Date.UTC(year, month, day))
  if (check.getUTCFullYear() !== year || check.getUTCMonth() !== month || check.getUTCDate() !== day) return null
  return { year, month, day }
}

/** "2025-04-15" → "15 / 04 / 2025", the typed form; "" for anything else. */
export function maskOfIso(iso: string): string {
  const p = partsOfIso(iso)
  return p ? `${pad(p.day)} / ${pad(p.month + 1)} / ${p.year}` : ''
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
  const month = m ? monthIndex[m[2].toLowerCase()] : undefined
  if (!m || month === undefined) return undefined
  const iso = isoOf(Number(m[3]), month, Number(m[1]))
  return partsOfIso(iso) ? iso : undefined
}

export const daysInMonth = (year: number, month: number) => new Date(Date.UTC(year, month + 1, 0)).getUTCDate()

/** 0 = Sunday. */
export const weekdayOf = (year: number, month: number, day: number) => new Date(Date.UTC(year, month, day)).getUTCDay()

/** Moves an ISO date by a number of days. */
export function addDays(iso: string, days: number): string {
  const p = partsOfIso(iso)
  if (!p) return iso
  const d = new Date(Date.UTC(p.year, p.month, p.day + days))
  return isoOf(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate())
}
