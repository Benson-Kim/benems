import { formatDate, formatDateTime } from '@/lib/dates'
import type { StoredRecord } from '@/lib/mockStore'

const formatWhen = (at: string) => (at.includes('T') ? formatDateTime(at) : formatDate(at))

export function EditedStamp({ record }: { record: Pick<StoredRecord, 'version' | 'edited'> }) {
  const by = record.edited?.by.trim()
  const at = record.edited?.at.trim()
  const when = at ? formatWhen(at) : ''
  const detail = by && when ? `Last edited by ${by}, ${when}` : by ? `Last edited by ${by}` : when ? `Last edited ${when}` : ''
  return (
    <p className="text-sm text-ink-soft">
      {detail ? `${detail} · version ${record.version}` : `Version ${record.version}`}
    </p>
  )
}
