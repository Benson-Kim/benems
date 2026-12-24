import type { ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'

const TONES: Record<string, string> = {
  live: 'bg-success/10 text-success',
  open: 'bg-success/10 text-success',
  scheduled: 'bg-warning/10 text-warning',
  accepted: '',
  expired: 'bg-warning/10 text-warning',
  revoked: 'bg-danger/10 text-danger',
}
const LABELS: Record<string, string> = { live: 'Live', open: 'Open', scheduled: 'Starts later', accepted: 'Accepted', expired: 'Expired', revoked: 'Revoked' }

export function StatePill({ state, label }: Readonly<{ state: string; label?: string }>) {
  return <StatusPill label={label ?? LABELS[state] ?? state} tone={TONES[state]} />
}

export function Alert({ children, tone = 'danger' }: Readonly<{ children: ReactNode; tone?: 'danger' | 'success' }>) {
  return (
    <p role={tone === 'danger' ? 'alert' : 'status'} className={`rounded-lg px-3 py-2 text-sm ${tone === 'danger' ? 'bg-danger/10 text-danger' : 'bg-success/10 text-success'}`}>
      {children}
    </p>
  )
}

/** Previous and next by offset: the server sends no total, so the last page is the first short one. */
export function OffsetPager({ offset, pageSize, hasMore, onChange, disabled }: Readonly<{ offset: number; pageSize: number; hasMore: boolean; onChange: (offset: number) => void; disabled?: boolean }>) {
  if (offset === 0 && !hasMore) return null
  return (
    <div className="flex items-center justify-end gap-2 text-sm">
      <Button size="sm" disabled={disabled || offset === 0} onClick={() => onChange(Math.max(0, offset - pageSize))}>
        Previous
      </Button>
      <span className="text-ink-soft">Page {Math.floor(offset / pageSize) + 1}</span>
      <Button size="sm" disabled={disabled || !hasMore} onClick={() => onChange(offset + pageSize)}>
        Next
      </Button>
    </div>
  )
}
