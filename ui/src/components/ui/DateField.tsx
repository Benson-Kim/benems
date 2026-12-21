import { useId, useRef, useState, type FocusEvent, type KeyboardEvent } from 'react'
import { CalendarDays, X } from 'lucide-react'
import { formatDate, isoOfMask, maskOfIso } from '@/lib/dates'
import { inputClass, labelClass } from '@/lib/formStyles'
import { formatDateMask } from '@/lib/masks'
import { Calendar } from './Calendar'
import { Popover } from './Popover'

// Date fields: type DD / MM / YYYY or pick from a calendar on the shared Popover. Values are ISO
// "YYYY-MM-DD" strings, '' when empty.

const iconButton = 'absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-1.5 text-ink-soft hover:bg-surface-muted hover:text-ink'

const outOfRangeHint = (min?: string, max?: string) => {
  if (min && max) return `Choose a date from ${formatDate(min)} to ${formatDate(max)}`
  return min ? `Choose ${formatDate(min)} or later` : `Choose ${formatDate(max ?? '')} or earlier`
}

interface DateFieldProps {
  /** controlled use: value and onChange */
  value?: string
  /** uncontrolled use, read from the form by name */
  defaultValue?: string
  onChange?: (iso: string) => void
  name?: string
  id?: string
  placeholder?: string
  disabled?: boolean
  min?: string
  max?: string
  'aria-label'?: string
  /** names the calendar for screen readers */
  label?: string
}

export function DateField({
  value,
  defaultValue = '',
  onChange,
  name,
  id,
  placeholder = 'DD / MM / YYYY',
  disabled,
  min,
  max,
  'aria-label': ariaLabel,
  label = 'Choose a date',
}: Readonly<DateFieldProps>) {
  const [own, setOwn] = useState(defaultValue)
  const current = value ?? own
  const [text, setText] = useState(maskOfIso(current))
  const [synced, setSynced] = useState(current)
  const [open, setOpen] = useState(false)
  const input = useRef<HTMLInputElement>(null)

  // A new value from outside (or from a pick) rewrites the typed text.
  if (current !== synced) {
    setSynced(current)
    setText(maskOfIso(current))
  }

  const commit = (iso: string) => {
    setOwn(iso)
    onChange?.(iso)
  }

  const outOfRange = (iso: string) => (!!min && iso < min) || (!!max && iso > max)
  const typed = isoOfMask(text)
  // A complete date outside min/max (such as a future date of birth) is refused: the field
  // turns red and shakes, and nothing is saved.
  const refused = typed !== null && outOfRange(typed)
  const hintId = useId()

  const type = (raw: string) => {
    const masked = formatDateMask(raw)
    setText(masked)
    if (!masked) commit('')
    const iso = isoOfMask(masked)
    if (iso && iso !== current && !outOfRange(iso)) commit(iso)
  }

  // Leaving the field (input, button and calendar) closes the calendar, and a half-typed or
  // refused date goes back to the last real one.
  const onBlur = (e: FocusEvent<HTMLDivElement>) => {
    if (e.currentTarget.contains(e.relatedTarget)) return
    setOpen(false)
    if (text !== '' && (typed === null || refused)) setText(maskOfIso(current))
  }
  // Escape closes only the calendar, not a panel or dialog the field sits in.
  const onEscape = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== 'Escape' || !open) return
    e.stopPropagation()
    setOpen(false)
    input.current?.focus()
  }

  return (
    <div onBlur={onBlur} onKeyDown={onEscape}>
      <Popover
        open={open}
        onClose={() => setOpen(false)}
        label={label}
        align="left"
        ariaOnTrigger={false}
        trigger={
          <div className="relative">
            <input
              ref={input}
              id={id}
              data-popover-return
              inputMode="numeric"
              autoComplete="off"
              aria-label={ariaLabel}
              aria-haspopup="dialog"
              aria-expanded={open}
              aria-invalid={refused || undefined}
              aria-describedby={refused ? hintId : undefined}
              disabled={disabled}
              placeholder={placeholder}
              value={text}
              onChange={(e) => type(e.target.value)}
              onClick={() => setOpen(true)}
              onKeyDown={(e) => {
                if (e.key === 'ArrowDown') {
                  e.preventDefault()
                  setOpen(true)
                }
              }}
              className={`${inputClass} pr-10 tabular-nums`}
            />
            {name && <input type="hidden" name={name} value={current} />}
            <button
              type="button"
              tabIndex={-1}
              aria-hidden="true"
              disabled={disabled}
              onClick={() => {
                setOpen((o) => !o)
                input.current?.focus()
              }}
              className={iconButton}
            >
              <CalendarDays className="size-4" />
            </button>
          </div>
        }
      >
        <Calendar
          start={current}
          min={min}
          max={max}
          onPick={(iso) => {
            commit(iso)
            setText(maskOfIso(iso))
            setOpen(false)
            input.current?.focus()
          }}
        />
      </Popover>
      {refused && (
        <p id={hintId} className="mt-1 text-[11px] text-danger">
          {outOfRangeHint(min, max)}
        </p>
      )}
    </div>
  )
}

export interface DateRange {
  from: string
  to: string
}

interface DateRangeFieldProps {
  value: DateRange
  onChange: (range: DateRange) => void
}

/**
 * A from–to range for filters, shown in place: both ends can be typed, or picked on the
 * range calendar. It sits inside filter popovers, so it opens no popover of its own.
 */
export function DateRangeField({ value, onChange }: Readonly<DateRangeFieldProps>) {
  const { from, to } = value

  // The first click starts a range, the second ends it (an earlier day swaps the ends), and a
  // click after a full range starts over.
  const pick = (iso: string) => {
    if (!from || to) onChange({ from: iso, to: '' })
    else if (iso < from) onChange({ from: iso, to: from })
    else onChange({ from, to: iso })
  }

  return (
    <div className="rounded-lg border border-line">
      <div className="grid grid-cols-2 gap-2 px-3 pt-3">
        <EndField label="From" value={from} onChange={(iso) => onChange({ from: iso, to })} />
        <EndField label="To" value={to} onChange={(iso) => onChange({ from, to: iso })} />
      </div>
      <div className="flex justify-center">
        <Calendar start={from} end={to} onPick={pick} />
      </div>
      {(from || to) && (
        <div className="border-t border-line px-3 py-2">
          <button
            type="button"
            onClick={() => onChange({ from: '', to: '' })}
            className="inline-flex items-center gap-1 rounded px-1.5 py-1 text-xs text-ink-soft hover:bg-surface-muted hover:text-ink"
          >
            <X className="size-3" /> Clear dates
          </button>
        </div>
      )}
    </div>
  )
}

/** One typed end of a range, inside the range popover. */
function EndField({ label, value, onChange }: Readonly<{ label: string; value: string; onChange: (iso: string) => void }>) {
  const [text, setText] = useState(maskOfIso(value))
  const [synced, setSynced] = useState(value)
  if (value !== synced) {
    setSynced(value)
    setText(maskOfIso(value))
  }
  return (
    <label className="block">
      <span className={labelClass}>{label}</span>
      <input
        inputMode="numeric"
        autoComplete="off"
        placeholder="DD / MM / YYYY"
        value={text}
        onChange={(e) => {
          const masked = formatDateMask(e.target.value)
          setText(masked)
          if (!masked) onChange('')
          const iso = isoOfMask(masked)
          if (iso) onChange(iso)
        }}
        className={`${inputClass} mt-1 px-2 tabular-nums`}
      />
    </label>
  )
}
