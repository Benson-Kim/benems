import { useId, useState, type FormEvent } from 'react'
import { Filter as FilterIcon, ChevronDown, X } from 'lucide-react'
import { labelClass } from '@/lib/formStyles'
import { defaultObservationFilters, activeObservationFilterCount, type ObservationFilters } from '@/lib/observationFilters'
import { Button, IconButton } from '@/components/ui/Button'
import { Popover } from '@/components/ui/Popover'
import { DateRangeField } from '@/components/ui/DateField'
import { SearchInput } from '@/components/ui/SearchInput'
import { Select } from '@/components/ui/Select'

const typeOptions = ['All Types', 'Strength', 'Improvement Area', 'Behavior', 'Participation', 'Other']
const statusOptions = ['All Statuses', 'Positive', 'Needs Attention', 'Neutral']
interface Props {
  value: ObservationFilters
  authors?: string[]
  onApply: (filters: ObservationFilters) => void
}

export function ObservationFilterPanel({ value, authors = [], onApply }: Readonly<Props>) {
  const fieldId = useId()
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(value)
  const extraAuthor = draft.recordedBy !== 'All Users' ? [draft.recordedBy] : []
  const userOptions = [
    'All Users',
    ...Array.from(new Set([...authors, ...extraAuthor].filter(Boolean))).sort(),
  ]

  const set = <K extends keyof ObservationFilters>(key: K, v: ObservationFilters[K]) =>
    setDraft((d) => ({ ...d, [key]: v }))

  const handleApply = (e?: FormEvent) => {
    e?.preventDefault()
    onApply(draft)
    setOpen(false)
  }

  const count = activeObservationFilterCount(value)

  return (
    <Popover
      open={open}
      onClose={() => setOpen(false)}
      label='Filter observations'
      className="w-[320px]"
      trigger={
        <Button
          type="button"
          onClick={() => {
            // Seed the draft from the latest applied value each time the
            // dropdown opens (no effect needed — this is the only place `open`
            // transitions from false to true).
            if (!open) setDraft(value)
            setOpen((v) => !v)
          }}
        >
          <FilterIcon className="size-4" aria-hidden="true" /> Filter
          {count > 0 && (
            <span className="flex h-4 min-w-4 items-center justify-center rounded-full bg-action px-1 text-[0.625rem] font-semibold tabular-nums text-white">
              {count}
            </span>
          )}
          <ChevronDown className={`size-3.5 transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
        </Button>
      }
    >
      <form onSubmit={handleApply}>
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <h3 className="text-sm font-semibold text-ink">Filter Observations</h3>
          <IconButton
            type="button"
            onClick={() => setOpen(false)}
            aria-label="Close"
          >
            <X className="size-4" />
          </IconButton>
        </div>

        <div className="max-h-[60vh] space-y-4 overflow-y-auto px-4 py-4">
          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-search`} className={labelClass}>Search</label>
            <SearchInput
              id={`${fieldId}-search`}
              value={draft.search}
              onChange={(v) => set('search', v)}
              placeholder="Search observations..."
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-type`} className={labelClass}>Type</label>
            <Select id={`${fieldId}-type`} value={draft.type} onChange={(v) => set('type', v)}>
              {typeOptions.map((t) => (
                <option key={t}>{t}</option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-status`} className={labelClass}>Status</label>
            <Select id={`${fieldId}-status`} value={draft.status} onChange={(v) => set('status', v)}>
              {statusOptions.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <label htmlFor={`${fieldId}-by`} className={labelClass}>Recorded By</label>
            <Select id={`${fieldId}-by`} value={draft.recordedBy} onChange={(v) => set('recordedBy', v)}>
              {userOptions.map((u) => (
                <option key={u}>{u}</option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <span className={labelClass}>Date Range</span>
            <DateRangeField
              value={{ from: draft.fromDate, to: draft.toDate }}
              onChange={({ from, to }) => setDraft((d) => ({ ...d, fromDate: from, toDate: to }))}
            />
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-line px-4 py-2.5">
          <Button
            type="button"
            onClick={() => setDraft(defaultObservationFilters)}
            variant="ghost"
            size="sm"
          >
            Clear filters
          </Button>
          <Button type="submit" variant="primary" size="sm">
            Apply Filters
          </Button>
        </div>
      </form>
    </Popover>
  )
}
