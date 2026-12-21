import { AlertCircle, CheckCircle2, type LucideIcon } from 'lucide-react'
import type { ReportCardState } from '@/lib/educationProgress'

const stateStyles: Record<ReportCardState, { icon: LucideIcon; className: string }> = {
  Received: { icon: CheckCircle2, className: 'bg-success/10 text-success' },
  Missing: { icon: AlertCircle, className: 'bg-warning/10 text-warning' },
}

const fallbackStyle = { icon: AlertCircle, className: 'bg-surface-muted text-ink-soft' }

export function ReportCardBadge({ state }: Readonly<{ state: ReportCardState }>) {
  const { icon: Icon, className } = stateStyles[state] ?? fallbackStyle
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${className}`}>
      <Icon className="size-3.5 shrink-0" aria-hidden="true" />
      {state}
    </span>
  )
}
