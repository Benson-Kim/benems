import { FilePlus2, Pencil, MessageSquare, Star, FileUp } from 'lucide-react'
import { Table, type Column } from '@/components/ui/Table'
import type { HistoryEntry } from '@/lib/educationTypes'
import { dayTimestamp } from '@/lib/sort'

const iconStyles: Record<HistoryEntry['icon'], { icon: typeof FilePlus2; className: string }> = {
  created: { icon: FilePlus2, className: 'bg-success/10 text-success' },
  edited: { icon: Pencil, className: 'bg-action/10 text-action' },
  comment: { icon: MessageSquare, className: 'bg-violet-100 text-violet-600' },
  observation: { icon: Star, className: 'bg-warning/10 text-warning' },
  'report-card': { icon: FileUp, className: 'bg-success/10 text-success' },
}

interface Props {
  entries: HistoryEntry[]
}

export function HistoryTab({ entries }: Readonly<Props>) {
  const columns: Column<HistoryEntry>[] = [
    {
      header: 'Date & Time',
      sortValue: (h) => dayTimestamp(h.date, h.time),
      accessor: (h) => {
        const style = iconStyles[h.icon]
        return (
          <span className="flex items-center gap-2.5">
            <span className={`flex size-7 shrink-0 items-center justify-center rounded-md ${style.className}`}>
              <style.icon className="size-3.5" />
            </span>
            <span>
              <span className="block text-sm font-medium text-ink">{h.date}</span>
              <span className="block text-xs text-ink-soft">{h.time}</span>
            </span>
          </span>
        )
      },
    },
    { header: 'Action', accessor: (h) => h.action, sortValue: (h) => h.action },
    {
      header: 'Performed By',
      sortValue: (h) => h.performedBy,
      accessor: (h) => (
        <span>
          <span className="block text-ink">{h.performedBy}</span>
          <span className="block text-xs text-action">{h.performedByRole}</span>
        </span>
      ),
    },
    { header: 'Details', accessor: (h) => h.details, sortValue: (h) => h.details },
  ]

  return (
    <div className="space-y-4">
      <Table columns={columns} rows={entries} rowKey={(h) => h.id} emptyMessage="No history recorded for this record." />
      <p className="text-sm text-ink-soft">
        Showing <span className="font-medium text-ink">1</span> to{' '}
        <span className="font-medium text-ink">{entries.length}</span> of{' '}
        <span className="font-medium text-ink">{entries.length}</span> history entries
      </p>
    </div>
  )
}
