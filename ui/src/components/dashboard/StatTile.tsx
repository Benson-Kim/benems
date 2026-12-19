import type { LucideIcon } from 'lucide-react'

interface StatTileProps {
  label: string
  value: number | string
  hint: string
  icon: LucideIcon
}

export function StatTile({ label, value, hint, icon: Icon }: StatTileProps) {
  return (
    <div className="flex items-start justify-between gap-3 rounded-xl border border-line bg-surface p-5">
      <div>
        <p className="text-sm font-medium text-ink-soft">{label}</p>
        <p className="mt-1 text-3xl font-bold tabular-nums text-ink">{value}</p>
        <p className="mt-1 text-xs text-ink-soft">{hint}</p>
      </div>
      <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-brand-red/10 text-brand-red">
        <Icon className="size-5" />
      </span>
    </div>
  )
}
