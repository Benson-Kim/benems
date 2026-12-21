import { Minus, TrendingDown, TrendingUp, type LucideIcon } from 'lucide-react'
import type { ProgressTrend } from '@/lib/educationProgress'

const trendStyles: Record<ProgressTrend, { icon: LucideIcon; className: string }> = {
  Improving: { icon: TrendingUp, className: 'text-success' },
  Steady: { icon: Minus, className: 'text-ink-soft' },
  Declining: { icon: TrendingDown, className: 'text-danger' },
}

interface Props {
  trend: ProgressTrend | null
  change: number | null
}

export function ProgressChange({ trend, change }: Readonly<Props>) {
  if (trend === null || change === null) return <span className="text-ink-soft">First term</span>

  const { icon: Icon, className } = trendStyles[trend]
  return (
    <span className={`inline-flex items-center gap-1.5 font-medium ${className}`}>
      <Icon className="size-4" />
      {trend}
      <span className="tabular-nums">
        {change > 0 ? '+' : ''}
        {change} {Math.abs(change) === 1 ? 'pt' : 'pts'}
      </span>
    </span>
  )
}
