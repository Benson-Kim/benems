import { formatDate, formatDateTime } from '@/lib/dates'
import type { StoredRecord } from '@/lib/mockStore'

const formatWhen = (at: string) => (at.includes('T') ? formatDateTime(at) : formatDate(at))

export function EditedStamp({ record }: { record: Pick<StoredRecord, 'version' | 'edited'> }) {
  return (
    <p className="text-sm text-ink-soft">
      {record.edited
        ? `Last edited by ${record.edited.by}, ${formatWhen(record.edited.at)} · version ${record.version}`
        : `Version ${record.version}`}
    </p>
  )
}
