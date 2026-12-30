import type { ReactNode } from 'react'

export function Fact({ label, children }: Readonly<{ label: string; children: ReactNode }>) {
  return (
    <div>
      <dt className="text-[0.6875rem] font-medium text-ink-soft">{label}</dt>
      <dd className="wrap-break-word text-sm text-ink">{children}</dd>
    </div>
  )
}

export const Card = ({ children }: Readonly<{ children: ReactNode }>) => (
  <article className="space-y-3 rounded-xl border border-line bg-surface p-4">{children}</article>
)

export function SectionHeading({ title, children }: Readonly<{ title: string; children?: ReactNode }>) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-base font-semibold text-ink">{title}</h2>
      {children}
    </div>
  )
}
