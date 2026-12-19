import type { CountItem } from '@/lib/dashboard'

interface BarListProps {
  title: string
  items: CountItem[]
  total: number
}

export function BarList({ title, items, total }: BarListProps) {
  const max = Math.max(1, ...items.map((item) => item.count))

  return (
    <section className="rounded-xl border border-line bg-surface p-5">
      <h2 className="text-base font-semibold text-ink">{title}</h2>
      <ul className="mt-4 space-y-3">
        {items.map((item) => (
          <li key={item.label} title={`${item.label}: ${item.count} of ${total}`}>
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <span className="truncate text-ink">{item.label}</span>
              <span className="shrink-0 tabular-nums text-ink-soft">
                <span className="font-semibold text-ink">{item.count}</span> · {Math.round((item.count / total) * 100)}%
              </span>
            </div>
            <div className="mt-1.5 h-2 rounded-full bg-surface-muted">
              <div
                className="h-2 rounded-full bg-brand-navy"
                style={{ width: `${(item.count / max) * 100}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
