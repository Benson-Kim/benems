import { useState } from 'react'
import { Filter as FilterIcon, ChevronDown, Search, X } from 'lucide-react'
import { inputClass, labelClass } from '@/lib/formStyles'
import { defaultObservationFilters, activeObservationFilterCount, type ObservationFilters } from '@/lib/observationFilters'
import { Button, IconButton } from '@/components/ui/Button'
import { Popover } from '@/components/ui/Popover'
import { DateRangeField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'

const typeOptions = ['All Types', 'Strength', 'Improvement Area', 'Behavior', 'Participation', 'Other']
const statusOptions = ['All Statuses', 'Positive', 'Needs Attention', 'Neutral']
const userOptions = ['All Users', 'Grace Wanjiku', 'Mr. David Mwangi', 'Mrs. Anne Kimani']


interface Props {
  value: ObservationFilters
  onApply: (filters: ObservationFilters) => void
}

export function ObservationFilterPanel({ value, onApply }: Readonly<Props>) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(value)


  const set = <K extends keyof ObservationFilters>(key: K, v: ObservationFilters[K]) =>
    setDraft((d) => ({ ...d, [key]: v }))

  const count = activeObservationFilterCount(value)

  return (
    <Popover
      open={open}
      onClose={() => setOpen(false)}
      label='Filter observations'
      className="w-[320px]"
      trigger={
        <Button
          onClick={() => {
            // Seed the draft from the latest applied value each time the
            // dropdown opens (no effect needed — this is the only place `open`
            // transitions from false to true).
            setDraft(value)
            setOpen((v) => !v)
          }}
        >
          <FilterIcon className="size-4" /> Filter
          {count > 0 && (
            <span className="flex size-4 items-center justify-center rounded-full bg-action text-[10px] font-semibold text-white">
              {count}
            </span>
          )}
          <ChevronDown className={`size-3.5 transition-transform ${open ? 'rotate-180' : ''}`} />
        </Button>
      }
    >
      <div className="flex items-center justify-between border-b border-line px-4 py-3">
        <h3 className="text-sm font-semibold text-ink">Filter Observations</h3>
        <IconButton
          onClick={() => setOpen(false)}
          aria-label="Close"
        >
          <X className="size-4" />
        </IconButton>
      </div>

      <div className="max-h-[60vh] space-y-4 overflow-y-auto px-4 py-4">
        <div className="space-y-1.5">
          <label className={labelClass}>Search</label>
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-ink-soft" />
            <input
              value={draft.search}
              onChange={(e) => set('search', e.target.value)}
              placeholder="Search observations..."
              className={`${inputClass} pl-9`}
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Type</label>
          <Select value={draft.type} onChange={(v) => set('type', v)}>
            {typeOptions.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </Select>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Status</label>
          <Select value={draft.status} onChange={(v) => set('status', v)}>
            {statusOptions.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </Select>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Recorded By</label>
          <Select value={draft.recordedBy} onChange={(v) => set('recordedBy', v)}>
            {userOptions.map((u) => (
              <option key={u}>{u}</option>
            ))}
          </Select>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Date Range</label>
          <DateRangeField
            value={{ from: draft.fromDate, to: draft.toDate }}
            onChange={({ from, to }) => setDraft((d) => ({ ...d, fromDate: from, toDate: to }))}
          />
        </div>
      </div>

      <div className="flex items-center justify-between border-t border-line px-4 py-2.5">
        <Button
          onClick={() => setDraft(defaultObservationFilters)} variant="ghost" size="sm"
        >
          Clear filters
        </Button>
        <Button
          onClick={() => {
            onApply(draft)
            setOpen(false)
          }} variant="primary" size="sm"
        >
          Apply Filters
        </Button>
      </div>
    </Popover>
  )
}
