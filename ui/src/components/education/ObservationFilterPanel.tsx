import { useEffect, useRef, useState } from 'react'
import { Filter as FilterIcon, ChevronDown, Search, X } from 'lucide-react'
import { defaultObservationFilters, activeObservationFilterCount, type ObservationFilters } from '@/lib/observationFilters'

const typeOptions = ['All Types', 'Strength', 'Improvement Area', 'Behavior', 'Participation', 'Other']
const statusOptions = ['All Statuses', 'Positive', 'Needs Attention', 'Neutral']
const userOptions = ['All Users', 'Grace Wanjiku', 'Mr. David Mwangi', 'Mrs. Anne Kimani']

const fieldLabel = 'text-xs font-medium text-ink-soft'
const selectClass =
  'w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink focus:border-action focus:outline-none'
const dateClass =
  'w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs text-ink focus:border-action focus:outline-none'

interface Props {
  value: ObservationFilters
  onApply: (filters: ObservationFilters) => void
}

export function ObservationFilterPanel({ value, onApply }: Props) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(value)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onClick)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onClick)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const set = <K extends keyof ObservationFilters>(key: K, v: ObservationFilters[K]) =>
    setDraft((d) => ({ ...d, [key]: v }))

  const count = activeObservationFilterCount(value)

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => {
          // Seed the draft from the latest applied value each time the
          // dropdown opens (no effect needed — this is the only place `open`
          // transitions from false to true).
          setDraft(value)
          setOpen((v) => !v)
        }}
        className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3.5 py-2 text-sm font-medium text-ink hover:bg-surface-muted"
      >
        <FilterIcon className="size-4" /> Filter
        {count > 0 && (
          <span className="flex size-4 items-center justify-center rounded-full bg-action text-[10px] font-semibold text-white">
            {count}
          </span>
        )}
        <ChevronDown className={`size-3.5 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>

      {open && (
        <div className="absolute right-0 z-30 mt-1.5 w-[320px] overflow-hidden rounded-xl border border-line bg-surface shadow-lg">
          <div className="flex items-center justify-between border-b border-line px-4 py-3">
            <h3 className="text-sm font-semibold text-ink">Filter Observations</h3>
            <button
              onClick={() => setOpen(false)}
              aria-label="Close"
              className="rounded-md p-1 text-ink-soft hover:bg-surface-muted"
            >
              <X className="size-4" />
            </button>
          </div>

          <div className="max-h-[60vh] space-y-4 overflow-y-auto px-4 py-4">
            <div className="space-y-1.5">
              <label className={fieldLabel}>Search</label>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-soft" />
                <input
                  value={draft.search}
                  onChange={(e) => set('search', e.target.value)}
                  placeholder="Search observations..."
                  className="w-full rounded-lg border border-line bg-surface py-2 pl-9 pr-3 text-sm text-ink placeholder:text-ink-soft focus:border-action focus:outline-none"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <label className={fieldLabel}>Type</label>
              <select value={draft.type} onChange={(e) => set('type', e.target.value)} className={selectClass}>
                {typeOptions.map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <label className={fieldLabel}>Status</label>
              <select value={draft.status} onChange={(e) => set('status', e.target.value)} className={selectClass}>
                {statusOptions.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <label className={fieldLabel}>Recorded By</label>
              <select value={draft.recordedBy} onChange={(e) => set('recordedBy', e.target.value)} className={selectClass}>
                {userOptions.map((u) => (
                  <option key={u}>{u}</option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <label className={fieldLabel}>Date Range</label>
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="date"
                  value={draft.fromDate}
                  onChange={(e) => set('fromDate', e.target.value)}
                  className={dateClass}
                />
                <input
                  type="date"
                  value={draft.toDate}
                  onChange={(e) => set('toDate', e.target.value)}
                  className={dateClass}
                />
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between border-t border-line px-4 py-2.5">
            <button
              onClick={() => setDraft(defaultObservationFilters)}
              className="text-sm font-medium text-ink-soft hover:text-ink"
            >
              Clear filters
            </button>
            <button
              onClick={() => {
                onApply(draft)
                setOpen(false)
              }}
              className="rounded-lg bg-action px-4 py-1.5 text-sm font-medium text-white hover:bg-action-hover"
            >
              Apply Filters
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
