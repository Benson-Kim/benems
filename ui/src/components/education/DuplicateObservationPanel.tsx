import { useId, useState } from 'react'
import { SidePanel } from '@/components/ui/SidePanel'
import { DateField } from '@/components/ui/DateField'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { Observation, ObservationStatus } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { useKept } from '@/components/ui/usePresence'
import { TextArea } from '@/components/ui/TextArea'
import { formatDate, localTodayIso } from '@/lib/dates'
import { Select } from '@/components/ui/Select'

const statuses: ObservationStatus[] = ['Positive', 'Needs Attention', 'Neutral']
const DESCRIPTION_LIMIT = 1000

interface Props {
  observation: Observation | null
  busy?: boolean
  error?: string | null
  onClose: () => void
  onDuplicate: (data: { title: string; description: string; status: ObservationStatus; date: string }) => void
}

export function DuplicateObservationPanel({ observation: current, busy = false, error, onClose, onDuplicate }: Readonly<Props>) {
  // Kept while the dialog animates closed after the parent clears it
  const observation = useKept(current)
  const fieldId = useId()
  const [title, setTitle] = useState(observation ? `${observation.title} (Copy)` : '')
  const [description, setDescription] = useState(observation?.description ?? '')
  const [status, setStatus] = useState<ObservationStatus>(observation?.status ?? 'Positive')
  const [observedDateIso, setObservedDateIso] = useState(localTodayIso)
  const [isDateHeld, setIsDateHeld] = useState(false)

  const currentId = current?.id ?? ''
  const [prevCurrentId, setPrevCurrentId] = useState(currentId)
  if (currentId !== prevCurrentId) {
    setPrevCurrentId(currentId)
    if (current) {
      setTitle(`${current.title} (Copy)`)
      setDescription(current.description)
      setStatus(current.status)
      setObservedDateIso(localTodayIso())
    }
  }

  if (!observation) return null

  return (
    <SidePanel
      open={!!current}
      onClose={onClose}
      title="Duplicate Observation"
      subtitle="Review and adjust the details before saving this as a new observation."
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            type="button"
            variant="primary"
            disabled={!current || busy || isDateHeld || !title.trim() || !description.trim()}
            onClick={() => {
              if (!current || busy || !title.trim() || !description.trim()) return
              const displayDate = formatDate(observedDateIso || localTodayIso())
              onDuplicate({ title: title.trim(), description: description.trim(), status, date: displayDate })
            }}
          >
            Save as New Observation
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        <div className="rounded-lg border border-line bg-surface-muted/60 p-3.5 text-sm text-ink-soft">
          Duplicating <span className="font-medium text-ink">{observation.title}</span> by {observation.author}
          , {observation.date}.
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-title`} className={labelClass}>
            Observation Title <span className="text-brand-red">*</span>
          </label>
          <input id={`${fieldId}-title`} value={title} onChange={(e) => setTitle(e.target.value)} className={inputClass} />
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-status`} className={labelClass}>
            Status <span className="text-brand-red">*</span>
          </label>
          <Select id={`${fieldId}-status`} value={status} onChange={(v) => setStatus(v as ObservationStatus)}>
            {statuses.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </Select>
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-description`} className={labelClass}>
            Observation Description <span className="text-brand-red">*</span>
          </label>
          <TextArea
            id={`${fieldId}-description`}
            value={description}
            maxLength={DESCRIPTION_LIMIT}
            onChange={(e) => setDescription(e.target.value)}
            rows={5}
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-date`} className={labelClass}>Date Observed</label>
          <DateField id={`${fieldId}-date`} value={observedDateIso} onChange={setObservedDateIso} max={localTodayIso()} onHeld={setIsDateHeld} />
        </div>
      </div>
    </SidePanel>
  )
}
