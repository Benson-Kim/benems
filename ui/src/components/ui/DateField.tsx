import { useEffect, useEffectEvent, useId, useRef, useState, type FocusEvent, type KeyboardEvent } from 'react'
import { CalendarDays, X } from 'lucide-react'
import { formatDate, isoOfMask, maskOfIso, partsOfIso } from '@/lib/dates'
import { inputClass, labelClass } from '@/lib/formStyles'
import { formatDateMask } from '@/lib/masks'
import { Calendar } from './Calendar'
import { Popover } from './Popover'

// Date fields: type DD / MM / YYYY or pick from a calendar on the shared Popover. Values are ISO
// "YYYY-MM-DD" strings, '' when empty.

const iconButton = 'absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-1.5 text-ink-soft hover:bg-surface-muted hover:text-ink disabled:cursor-not-allowed disabled:opacity-50'

const outOfRangeHint = (min?: string, max?: string) => {
  if (min && max) return `Choose a date from ${formatDate(min)} to ${formatDate(max)}`
  if (min) return `Choose ${formatDate(min)} or later`
  if (max) return `Choose ${formatDate(max)} or earlier`
  return ''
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
  /** Outside a <form>, whoever saves must wait while this is true: the date on screen is not the one in `value`. */
  onHeld?: (isHeld: boolean) => void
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
  onHeld,
}: Readonly<DateFieldProps>) {
  const safeMin = min && partsOfIso(min) ? min : undefined
  const safeMax = max && partsOfIso(max) ? max : undefined
  const [own, setOwn] = useState(defaultValue)
  const current = value ?? own
  const [text, setText] = useState(() => maskOfIso(current))
  const [synced, setSynced] = useState(current)
  const [open, setOpen] = useState(false)
  const input = useRef<HTMLInputElement>(null)

  // A new value from outside (or from a pick) rewrites the typed text.
  if (current !== synced) {
    setSynced(current)
    setText(maskOfIso(current))
  }
  if (disabled && open) setOpen(false)

  const commit = (iso: string) => {
    if (disabled) return
    setOwn(iso)
    onChange?.(iso)
  }

  const outOfRange = (iso: string) => (!!safeMin && iso < safeMin) || (!!safeMax && iso > safeMax)
  const typed = isoOfMask(text)
  // A complete date outside min/max (such as a future date of birth) or an impossible calendar
  // date (such as 31 / 02 / 2025) is refused: the field turns red and nothing is saved.
  const refused = typed !== null && outOfRange(typed)
  const impossible = text.length === 14 && typed === null
  const [hasLeft, setHasLeft] = useState(false)
  const unfinished = hasLeft && text !== '' && typed === null && !impossible
  const invalid = refused || impossible || unfinished
  /** What was typed is on screen but not in the value, so saving would drop it without a word. */
  const isHeld = !disabled && text !== maskOfIso(current)
  useEffect(() => {
    if (!isHeld) return
    const field = input.current
    const form = field?.form
    const hold = (e: Event) => {
      e.preventDefault()
      e.stopImmediatePropagation()
      setHasLeft(true)
      field?.focus()
    }
    form?.addEventListener('submit', hold, true)
    onHeld?.(true)
    return () => {
      form?.removeEventListener('submit', hold, true)
      onHeld?.(false)
    }
  }, [isHeld, onHeld])
  // Changing the other date of a pair can bring a refused date back into range.
  const acceptable = isHeld && !refused ? typed : null
  const handOver = useEffectEvent(commit)
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- a field without `value` keeps the date itself
    if (acceptable) handOver(acceptable)
  }, [acceptable])
  const fieldId = useId()
  const hintId = `${fieldId}-hint`
  const dialogId = `${fieldId}-dialog`

  const type = (raw: string) => {
    const masked = formatDateMask(raw)
    setText(masked)
    setHasLeft(false)
    if (!masked) commit('')
    const iso = isoOfMask(masked)
    if (!iso || outOfRange(iso)) return
    if (iso !== current) commit(iso)
    setOpen(false)
  }

  const onBlur = (e: FocusEvent<HTMLDivElement>) => {
    if (e.currentTarget.contains(e.relatedTarget)) return
    setOpen(false)
    setHasLeft(true)
  }
  // Escape closes only the calendar, not a panel or dialog the field sits in.
  const onEscape = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== 'Escape' || !open) return
    e.preventDefault()
    e.stopPropagation()
    e.nativeEvent.stopPropagation()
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
        panelId={dialogId}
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
              aria-controls={open ? dialogId : undefined}
              aria-invalid={invalid || undefined}
              aria-describedby={invalid ? hintId : undefined}
              disabled={disabled}
              placeholder={placeholder}
              value={text}
              onChange={(e) => type(e.target.value)}
              onClick={() => !disabled && setOpen(true)}
              onKeyDown={(e) => {
                if (disabled) return
                if (e.key === 'ArrowDown') {
                  e.preventDefault()
                  setOpen(true)
                } else if (e.key === 'Enter' && text !== '' && (typed === null || refused)) {
                  e.preventDefault()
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
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => {
                setOpen((o) => !o)
                input.current?.focus()
              }}
              className={iconButton}
            >
              <CalendarDays aria-hidden="true" className="size-4" />
            </button>
          </div>
        }
      >
        <Calendar
          start={current}
          min={safeMin}
          max={safeMax}
          onPick={(iso) => {
            commit(iso)
            setText(maskOfIso(iso))
            setOpen(false)
            input.current?.focus()
          }}
        />
      </Popover>
      {invalid && (
        <p id={hintId} role="alert" className="mt-1 text-[0.6875rem] text-danger">
          {impossible ? 'Enter a valid calendar date' : unfinished ? 'Finish this date, or clear it' : outOfRangeHint(safeMin, safeMax)}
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
        <EndField
          label="From"
          value={from}
          onChange={(iso) => onChange(iso && to && iso > to ? { from: to, to: iso } : { from: iso, to })}
        />
        <EndField
          label="To"
          value={to}
          onChange={(iso) => onChange(from && iso && from > iso ? { from: iso, to: from } : { from, to: iso })}
        />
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
            <X aria-hidden="true" className="size-3" /> Clear dates
          </button>
        </div>
      )}
    </div>
  )
}

/** One typed end of a range, inside the range popover. */
function EndField({ label, value, onChange }: Readonly<{ label: string; value: string; onChange: (iso: string) => void }>) {
  const [text, setText] = useState(() => maskOfIso(value))
  const [synced, setSynced] = useState(value)
  if (value !== synced) {
    setSynced(value)
    setText(maskOfIso(value))
  }
  const impossible = text.length === 14 && isoOfMask(text) === null
  return (
    <label className="block">
      <span className={labelClass}>{label}</span>
      <input
        inputMode="numeric"
        autoComplete="off"
        placeholder="DD / MM / YYYY"
        aria-invalid={impossible || undefined}
        value={text}
        onChange={(e) => {
          const masked = formatDateMask(e.target.value)
          setText(masked)
          if (!masked) onChange('')
          const iso = isoOfMask(masked)
          if (iso) onChange(iso)
        }}
        onBlur={() => {
          if (text !== '' && isoOfMask(text) === null) setText(maskOfIso(value))
        }}
        className={`${inputClass} mt-1 px-2 tabular-nums`}
      />
    </label>
  )
}
