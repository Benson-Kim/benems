import type { LucideIcon } from 'lucide-react'

interface StatTileProps {
  label: string
  value: number | string
  hint: string
  icon: LucideIcon
}

export function StatTile({ label, value, hint, icon: Icon }: Readonly<StatTileProps>) {
  return (
    <div className="flex items-start justify-between gap-3 rounded-xl border border-line bg-surface p-4">
      <div className="min-w-0">
        <p className="text-xs font-medium text-ink-soft">{label}</p>
        <p className="mt-1 text-xl font-bold tracking-tight tabular-nums text-ink">{value}</p>
        <p className="mt-1 text-[0.6875rem] text-ink-soft">{hint}</p>
      </div>
      <span aria-hidden="true" className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-action/10 text-action">
        <Icon className="size-4" />
      </span>
    </div>
  )
}
