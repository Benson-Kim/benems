import type { ReactNode } from 'react'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import { label, toneFor } from '@/lib/missions'

export const unknown = (text = 'Not recorded') => <span className="text-ink-soft">{text}</span>
export const count = (n: number | null) => (n === null ? unknown() : <span className="tabular-nums">{n}</span>)
export const date = (iso: string | null) => (iso ? <span className="whitespace-nowrap tabular-nums">{formatDate(iso)}</span> : unknown('Not set'))
export const pill = (code: string) => <StatusPill label={label(code)} tone={toneFor(code)} />
export const stacked = (main: ReactNode, detail: ReactNode) => (
  <span className="block space-y-1">
    <span className="block">{main}</span>
    {detail ? <span className="block text-[0.6875rem] text-ink-soft">{detail}</span> : null}
  </span>
)
export const named = (text: string, detail: string) => (
  <span className="block">
    <span className="block font-medium">{text}</span>
    <span className="block text-[0.6875rem] text-ink-soft">{detail}</span>
  </span>
)
