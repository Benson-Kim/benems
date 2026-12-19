import { AlertCircle, CheckCircle2, type LucideIcon } from 'lucide-react'
import type { ReportCardState } from '@/lib/educationProgress'

const stateStyles: Record<ReportCardState, { icon: LucideIcon; className: string }> = {
  Received: { icon: CheckCircle2, className: 'bg-success/10 text-success' },
  Missing: { icon: AlertCircle, className: 'bg-warning/10 text-warning' },
}

export function ReportCardBadge({ state }: { state: ReportCardState }) {
  const { icon: Icon, className } = stateStyles[state]
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${className}`}>
      <Icon className="size-3.5" />
      {state}
    </span>
  )
}
