import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

interface Props {
  icon: LucideIcon
  title: string
  children: ReactNode
  actions?: ReactNode
  footer?: ReactNode
}

export function EmptyState({ icon: Icon, title, children, actions, footer }: Readonly<Props>) {
  return (
    <div className="mx-auto max-w-xl rounded-xl border border-line bg-surface p-10 text-center">
      <span className="mx-auto flex size-12 items-center justify-center rounded-lg bg-action/10 text-action">
        <Icon className="size-6" />
      </span>
      <h1 className="mt-4 text-xl font-bold text-ink">{title}</h1>
      <p className="mt-2 text-sm text-ink-soft">{children}</p>
      {footer && <div className="mx-auto mt-4 max-w-sm">{footer}</div>}
      {actions && <div className="mt-6 flex flex-wrap justify-center gap-3">{actions}</div>}
    </div>
  )
}
