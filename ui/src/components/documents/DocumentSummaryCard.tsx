import { FileText } from 'lucide-react'

interface DocumentSummaryCardProps {
  name: string
  meta: string
  metaSecondary?: string
}

export function DocumentSummaryCard({ name, meta, metaSecondary }: DocumentSummaryCardProps) {
  return (
    <div className="flex items-start gap-3 rounded-lg border border-line bg-surface-muted px-4 py-3">
      <span aria-hidden="true" className="flex size-9 shrink-0 items-center justify-center rounded-md bg-action/10 text-action">
        <FileText className="size-5" />
      </span>
      <div className="min-w-0">
        <p className="truncate text-sm font-semibold text-ink">{name}</p>
        <p className="text-xs text-ink-soft">{meta}</p>
        {metaSecondary && <p className="text-xs text-ink-soft">{metaSecondary}</p>}
      </div>
    </div>
  )
}
