import type { ReactNode } from 'react'

export function Field({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-[0.6875rem] font-medium uppercase tracking-wide text-ink-soft">{name}</dt>
      <dd className="mt-1 text-xs font-medium text-ink">{children}</dd>
    </div>
  )
}
