import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'

interface Props {
  title: string
  back?: { to: string; label: string }
  children?: ReactNode
}

export function PageHeading({ title, back, children }: Readonly<Props>) {
  return (
    <header className="space-y-2">
      {back && (
        <Link to={back.to} className="inline-flex items-center gap-1.5 text-sm font-medium text-action">
          <ArrowLeft className="size-4" aria-hidden="true" /> {back.label}
        </Link>
      )}
      <h1 className="wrap-break-word text-2xl font-bold text-ink">{title}</h1>
      {children && <p className="text-sm text-ink-soft">{children}</p>}
    </header>
  )
}
