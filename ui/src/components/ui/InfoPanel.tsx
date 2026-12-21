import { Info } from 'lucide-react'
import type { ReactNode } from 'react'

interface Props {
  title: string
  children: ReactNode
}

export function InfoPanel({ title, children }: Readonly<Props>) {
  return (
    <div className="rounded-xl bg-action/5 p-4">
      <div className="mb-1.5 flex items-center gap-2">
        <Info className="size-4 shrink-0 text-action" aria-hidden="true" />
        <h3 className="text-sm font-semibold text-ink">{title}</h3>
      </div>
      <div className="space-y-2 text-xs leading-relaxed text-ink-soft">{children}</div>
    </div>
  )
}
