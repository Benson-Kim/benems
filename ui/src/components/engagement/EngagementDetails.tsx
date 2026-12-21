import { EngagementTypeLabel } from './EngagementTypeLabel'
import type { EngagementRow } from '@/lib/engagement'

export function EngagementDetails({ engagement }: { engagement: EngagementRow }) {
  return (
    <>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink">
        <EngagementTypeLabel type={engagement.type} />
        <span className="text-ink-soft">Recorded by {engagement.staff}</span>
      </p>
      <p className="text-xs text-ink-soft">{engagement.summary}</p>
    </>
  )
}
