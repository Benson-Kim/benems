import { Star, AlertTriangle, Info } from 'lucide-react'
import { SidePanel } from '@/components/ui/SidePanel'
import type { Observation } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { useKept } from '@/components/ui/usePresence'

const typeStyles: Record<Observation['type'], { icon: typeof Star; className: string; badgeClass: string }> = {
  positive: { icon: Star, className: 'bg-success/10 text-success', badgeClass: 'bg-success/10 text-success' },
  'needs-attention': { icon: AlertTriangle, className: 'bg-warning/10 text-warning', badgeClass: 'bg-warning/10 text-warning' },
  neutral: { icon: Info, className: 'bg-action/10 text-action', badgeClass: 'bg-action/10 text-action' },
}

interface Props {
  observation: Observation | null
  onClose: () => void
}

export function ViewObservationPanel({ observation: current, onClose }: Readonly<Props>) {
  // Kept while the dialog animates closed after the parent clears it
  const observation = useKept(current)
  if (!observation) return null
  const style = typeStyles[observation.type] ?? typeStyles.neutral

  return (
    <SidePanel
      open={!!current}
      onClose={onClose}
      title="Observation Details"
      footer={<Button variant="secondary" onClick={onClose}>Close</Button>}
    >
      <div className="space-y-5">
        <div className="flex items-start gap-3">
          <span className={`flex size-10 shrink-0 items-center justify-center rounded-full ${style.className}`}>
            <style.icon className="size-5" aria-hidden="true" />
          </span>
          <div>
            <p className="text-sm font-semibold text-ink">{observation.title}</p>
            <span className={`mt-1 inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${style.badgeClass}`}>
              {observation.status}
            </span>
          </div>
        </div>

        <div className="space-y-1.5">
          <p className="text-sm font-medium text-ink-soft">Description</p>
          <p className="text-sm text-ink">{observation.description}</p>
        </div>

        <dl className="space-y-3 rounded-lg border border-line p-4 text-sm">
          {observation.observationType && (
            <div className="flex items-center justify-between">
              <dt className="text-ink-soft">Observation Type</dt>
              <dd className="font-medium text-ink">{observation.observationType}</dd>
            </div>
          )}
          {observation.subject && (
            <div className="flex items-center justify-between">
              <dt className="text-ink-soft">Subject</dt>
              <dd className="font-medium text-ink">{observation.subject}</dd>
            </div>
          )}
          <div className="flex items-center justify-between">
            <dt className="text-ink-soft">Observed By</dt>
            <dd className="font-medium text-ink">{observation.author}</dd>
          </div>
          <div className="flex items-center justify-between">
            <dt className="text-ink-soft">Date Observed</dt>
            <dd className="font-medium tabular-nums text-ink">{observation.date}, {observation.time}</dd>
          </div>
          {observation.visibility && (
            <div className="flex items-center justify-between">
              <dt className="text-ink-soft">Visibility</dt>
              <dd className="font-medium text-ink">{observation.visibility}</dd>
            </div>
          )}
        </dl>
      </div>
    </SidePanel>
  )
}
