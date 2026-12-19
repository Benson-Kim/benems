import { useState } from 'react'
import { SidePanel } from '@/components/ui/SidePanel'
import { ModalButton } from '@/components/ui/Modal'
import { DateField } from '@/components/ui/DateField'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { Observation, ObservationStatus } from '@/lib/educationTypes'

const statuses: ObservationStatus[] = ['Positive', 'Needs Attention', 'Neutral']
const DESCRIPTION_LIMIT = 1000

interface Props {
  observation: Observation | null
  onClose: () => void
  onDuplicate: (data: { title: string; description: string; status: ObservationStatus }) => void
}

export function DuplicateObservationPanel({ observation, onClose, onDuplicate }: Props) {
  const [title, setTitle] = useState(observation ? `${observation.title} (Copy)` : '')
  const [description, setDescription] = useState(observation?.description ?? '')
  const [status, setStatus] = useState<ObservationStatus>(observation?.status ?? 'Positive')

  // Reset the draft back to the source observation whenever the panel is dismissed,
  // by way of either path, so re-opening it for a different observation starts clean.
  const reset = () => {
    setTitle(observation ? `${observation.title} (Copy)` : '')
    setDescription(observation?.description ?? '')
    setStatus(observation?.status ?? 'Positive')
  }

  const handleClose = () => {
    reset()
    onClose()
  }

  if (!observation) return null

  return (
    <SidePanel
      open={!!observation}
      onClose={handleClose}
      title="Duplicate Observation"
      subtitle="Review and adjust the details before saving this as a new observation."
      footer={
        <>
          <ModalButton variant="secondary" onClick={handleClose}>Cancel</ModalButton>
          <ModalButton
            variant="primary"
            disabled={!title.trim() || !description.trim()}
            onClick={() => {
              onDuplicate({ title, description, status })
              reset()
            }}
          >
            Save as New Observation
          </ModalButton>
        </>
      }
    >
      <div className="space-y-5">
        <div className="rounded-lg border border-line bg-surface-muted/60 p-3.5 text-sm text-ink-soft">
          Duplicating <span className="font-medium text-ink">{observation.title}</span> by {observation.author}
          , {observation.date}.
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>
            Observation Title <span className="text-brand-red">*</span>
          </label>
          <input value={title} onChange={(e) => setTitle(e.target.value)} className={inputClass} />
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>
            Status <span className="text-brand-red">*</span>
          </label>
          <select value={status} onChange={(e) => setStatus(e.target.value as ObservationStatus)} className={inputClass}>
            {statuses.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>
            Observation Description <span className="text-brand-red">*</span>
          </label>
          <div className="relative">
            <textarea
              value={description}
              maxLength={DESCRIPTION_LIMIT}
              onChange={(e) => setDescription(e.target.value)}
              rows={5}
              className={`${inputClass} resize-none pb-6`}
            />
            <span className="pointer-events-none absolute bottom-2 right-3 text-xs text-ink-soft">
              {description.length}/{DESCRIPTION_LIMIT}
            </span>
          </div>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Date Observed</label>
          <DateField value="Today" />
        </div>
      </div>
    </SidePanel>
  )
}
