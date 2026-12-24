import { useState } from 'react'
import { MoreVertical, Eye, Pencil, Copy, Trash2, Star, AlertTriangle, Info } from 'lucide-react'
import { Menu, type MenuItem } from '@/components/ui/Menu'
import { useContextMenu } from '@/components/ui/useContextMenu'
import { ObservationFilterPanel } from './ObservationFilterPanel'
import { isoOfDisplay } from '@/lib/dates'
import { defaultObservationFilters, type ObservationFilters } from '@/lib/observationFilters'
import type { Observation } from '@/lib/educationTypes'
import { Button, IconButton } from '@/components/ui/Button'

const typeStyles: Record<Observation['type'], { icon: typeof Star; iconClass: string; badgeClass: string }> = {
  positive: { icon: Star, iconClass: 'bg-success/10 text-success', badgeClass: 'bg-success/10 text-success' },
  'needs-attention': { icon: AlertTriangle, iconClass: 'bg-warning/10 text-warning', badgeClass: 'bg-warning/10 text-warning' },
  neutral: { icon: Info, iconClass: 'bg-action/10 text-action', badgeClass: 'bg-action/10 text-action' },
}

interface Props {
  observations: Observation[]
  onAddObservation?: () => void
  onViewDetails: (o: Observation) => void
  onEdit?: (o: Observation) => void
  onDuplicate?: (o: Observation) => void
  onDelete?: (o: Observation) => void
  /** Which observations offer the delete action; every one when left out. */
  canDelete?: (o: Observation) => boolean
}

export function ObservationsTab({ observations, onAddObservation, onViewDetails, onEdit, onDuplicate, onDelete, canDelete }: Readonly<Props>) {
  const [filters, setFilters] = useState<ObservationFilters>(defaultObservationFilters)
  const context = useContextMenu()

  const actionsFor = (o: Observation): MenuItem[] => {
    const items: MenuItem[] = [{ label: 'View Details', icon: Eye, onClick: () => onViewDetails(o) }]
    if (onEdit) items.push({ label: 'Edit Observation', icon: Pencil, onClick: () => onEdit(o) })
    if (onDuplicate) items.push({ label: 'Duplicate', icon: Copy, onClick: () => onDuplicate(o) })
    if (onDelete && (!canDelete || canDelete(o))) items.push({ label: 'Delete Observation', icon: Trash2, onClick: () => onDelete(o), variant: 'danger', divider: true })
    return items
  }

  const authors = Array.from(new Set(observations.map((o) => o.author).filter(Boolean))).sort()

  const filtered = observations.filter((o) => {
    const q = filters.search.trim().toLowerCase()
    if (q && !o.title.toLowerCase().includes(q) && !o.description.toLowerCase().includes(q)) return false
    if (filters.type !== 'All Types' && (o.observationType ?? 'Other') !== filters.type) return false
    if (filters.status !== 'All Statuses' && o.status !== filters.status) return false
    if (filters.recordedBy !== 'All Users' && o.author !== filters.recordedBy) return false
    if (filters.fromDate || filters.toDate) {
      const iso = isoOfDisplay(o.date)
      if (!iso) return false
      if (filters.fromDate && iso < filters.fromDate) return false
      if (filters.toDate && iso > filters.toDate) return false
    }
    return true
  })

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        {onAddObservation ? (
          <Button type="button" onClick={onAddObservation} variant="primary">
            Add Observation
          </Button>
        ) : <span />}
        <ObservationFilterPanel value={filters} authors={authors} onApply={setFilters} />
      </div>

      <div className="space-y-3.5">
        {filtered.length === 0 && (
          <p className="rounded-xl border border-dashed border-line bg-surface-subtle px-4 py-6 text-center text-sm text-ink-soft">
            {observations.length === 0
              ? 'No observations recorded for this term yet.'
              : 'No observations match your current filters.'}
          </p>
        )}
        {filtered.map((o) => {
          const style = typeStyles[o.type] ?? typeStyles.neutral
          return (
            <div
              key={o.id}
              onContextMenu={(e) => context.openAt(e, actionsFor(o), o.id)}
              className={`rounded-xl border border-line p-4 transition-shadow ${context.activeKey === o.id ? "ring-2 ring-action/25" : ""}`}
            >
              <div className="flex items-start gap-3">
                <span className={`flex size-9 shrink-0 items-center justify-center rounded-full ${style.iconClass}`}>
                  <style.icon className="size-4" aria-hidden="true" />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-start justify-between gap-3">
                    <p className="text-sm font-semibold text-ink">{o.title}</p>
                    <div className="flex shrink-0 items-center gap-2.5">
                      <span className={`whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${style.badgeClass}`}>
                        {o.status}
                      </span>
                      <Menu
                        trigger={
                          <IconButton aria-label="Observation actions">
                            <MoreVertical className="size-4" />
                          </IconButton>
                        }
                        items={actionsFor(o)}
                      />
                    </div>
                  </div>
                  <p className="mt-1 text-xs text-ink-soft">{o.description}</p>
                  <p className="mt-2 text-xs text-ink-soft">
                    By {o.author} &middot; {o.date}, {o.time}
                  </p>
                </div>
              </div>
            </div>
          )
        })}
      </div>

      <p className="text-sm text-ink-soft">
        Showing <span className="font-medium text-ink">{filtered.length === 0 ? 0 : 1}</span> to{' '}
        <span className="font-medium text-ink">{filtered.length}</span> of{' '}
        <span className="font-medium text-ink">{observations.length}</span> observations
      </p>
      {context.menu}
    </div>
  )
}
