import type { ReactNode } from 'react'

export function Field({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-medium uppercase tracking-wide text-ink-soft">{name}</dt>
      <dd className="mt-1 text-sm text-ink">{children}</dd>
    </div>
  )
}
