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
