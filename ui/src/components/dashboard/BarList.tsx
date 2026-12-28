import type { CountItem } from '@/lib/dashboard'

interface BarListProps {
  title: string
  items: CountItem[]
  total: number
}

export function BarList({ title, items, total }: Readonly<BarListProps>) {
  let max = 1
  for (const item of items) {
    if (Number.isFinite(item.count) && item.count > max) max = item.count
  }

  return (
    <section className="min-w-0 rounded-xl border border-line bg-surface p-4">
      <h2 className="text-sm font-semibold text-ink">{title}</h2>
      <ul className="mt-3 space-y-2.5">
        {items.map((item) => (
          <li key={item.label} title={`${item.label}: ${item.count} of ${total}`}>
            <div className="flex items-baseline justify-between gap-3 text-xs">
              <span className="truncate text-ink">{item.label}</span>
              <span className="shrink-0 tabular-nums text-ink-soft">
                <span className="font-semibold text-ink">{item.count}</span> · {total > 0 ? Math.round((item.count / total) * 100) : 0}%
              </span>
            </div>
            <div className="mt-1 h-1.5 rounded-full bg-surface-muted">
              <div
                className="h-1.5 rounded-full bg-brand-navy"
                style={{ width: `${Math.max(0, Math.min(100, Number.isFinite(item.count) ? (item.count / max) * 100 : 0))}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
