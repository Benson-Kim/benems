import { Star } from 'lucide-react'
import type { Observation } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'

interface Props {
  observations: Observation[]
  onViewAll: () => void
}

export function ObservationsPreviewCard({ observations, onViewAll }: Readonly<Props>) {
  const latest = observations[observations.length - 1]

  return (
    <div className="rounded-xl border border-line bg-surface p-5">
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <span className="flex size-8 items-center justify-center rounded-lg bg-warning/10 text-warning">
            <Star className="size-4" />
          </span>
          <h2 className="text-base font-semibold text-ink">Observations</h2>
        </div>
        <Button onClick={onViewAll} variant="link">
          View all
        </Button>
      </div>

      {latest ? (
        <div className="rounded-lg bg-amber-50 p-3.5">
          <p className="text-sm text-ink-soft">{latest.description}</p>
          <p className="mt-2 text-sm font-medium text-ink">{latest.author}</p>
          <p className="text-xs text-ink-soft">{latest.date}</p>
        </div>
      ) : (
        <p className="text-sm text-ink-soft">No observations recorded yet.</p>
      )}
    </div>
  )
}
