import { useState, type KeyboardEvent } from 'react'
import { ChevronDown, ChevronUp, Clock, X } from 'lucide-react'
import { inputClass } from '@/lib/formStyles'
import { Popover } from './Popover'
import { useDirectionalSwap } from './useDirectionalSwap'

// A time of day: rolling hour and minute steppers with an AM/PM switch, on the shared Popover.
// The value is "HH:MM" on a 24-hour clock (as a native time input gives), '' when empty.

const pad = (n: number) => String(n).padStart(2, '0')

function partsOf(value: string) {
  const m = /^(\d{2}):(\d{2})$/.exec(value)
  const h24 = m ? Number(m[1]) : 9
  const minute = m ? Number(m[2]) : 0
  return { hour: h24 % 12 || 12, minute, pm: h24 >= 12 }
}

const valueOf = (hour: number, minute: number, pm: boolean) => `${pad((hour % 12) + (pm ? 12 : 0))}:${pad(minute)}`

const formatTime = (value: string) => {
  if (!value) return ''
  const { hour, minute, pm } = partsOf(value)
  return `${hour}:${pad(minute)} ${pm ? 'PM' : 'AM'}`
}

/** One up/down stepper whose number rolls in the direction of the step; arrow keys step too.
 * The value changes at once (so quick steps all count); only the shown number waits for the
 * roll, keeping the old number on screen as it slides out. */
function Stepper({ value, label, onStep }: Readonly<{ value: number; label: string; onStep: (dir: -1 | 1) => void }>) {
  const roll = useDirectionalSwap('y', 9, 85)
  const [rolling, setRolling] = useState(false)
  const [outgoing, setOutgoing] = useState(value)
  const step = (dir: -1 | 1) => {
    if (!rolling) setOutgoing(value)
    setRolling(true)
    onStep(dir)
    roll.swap(dir, () => setRolling(false))
  }
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return
    e.preventDefault()
    step(e.key === 'ArrowUp' ? 1 : -1)
  }
  return (
    <div className="flex flex-col items-center">
      <button type="button" tabIndex={-1} aria-label={`Increase ${label}`} onClick={() => step(1)} className="rounded p-0.5 text-ink-soft hover:text-ink">
        <ChevronUp className="size-3.5" />
      </button>
      <div
        role="spinbutton"
        tabIndex={0}
        aria-label={label}
        aria-valuenow={value}
        onKeyDown={onKey}
        className="flex h-8 w-10 items-center justify-center overflow-hidden rounded border border-line focus-visible:border-action focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/15"
      >
        <span className="text-xs font-semibold tabular-nums text-ink" style={roll.style('all 140ms var(--ease-standard)')}>
          {pad(rolling ? outgoing : value)}
        </span>
      </div>
      <button type="button" tabIndex={-1} aria-label={`Decrease ${label}`} onClick={() => step(-1)} className="rounded p-0.5 text-ink-soft hover:text-ink">
        <ChevronDown className="size-3.5" />
      </button>
    </div>
  )
}

interface TimeFieldProps {
  value: string
  onChange: (value: string) => void
  placeholder?: string
  'aria-label'?: string
}

export function TimeField({ value, onChange, placeholder = 'Choose a time', 'aria-label': ariaLabel }: Readonly<TimeFieldProps>) {
  const [open, setOpen] = useState(false)
  const { hour, minute, pm } = partsOf(value)
  const set = (h: number, m: number, p: boolean) => onChange(valueOf(h, m, p))

  return (
    <div
      onKeyDown={(e) => {
        // Escape closes only the steppers, not a panel or dialog the field sits in.
        if (e.key !== 'Escape' || !open) return
        e.stopPropagation()
        setOpen(false)
      }}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false)
      }}
    >
      <Popover
        open={open}
        onClose={() => setOpen(false)}
        label={ariaLabel ?? 'Choose a time'}
        align="left"
        trigger={
          <button
            type="button"
            aria-label={ariaLabel ? `${ariaLabel}: ${formatTime(value) || 'not set'}` : undefined}
            onClick={() => {
              if (!open && !value) set(hour, minute, pm)
              setOpen((o) => !o)
            }}
            className={`${inputClass} relative pr-10 text-left tabular-nums ${value ? '' : 'text-ink-soft'}`}
          >
            {formatTime(value) || placeholder}
            <Clock className="pointer-events-none absolute right-3 top-1/2 size-4 -translate-y-1/2 text-ink-soft" />
          </button>
        }
      >
        {/* preventDefault: a click here must not reach a <label> around the field, whose default
            action would click the field and close the steppers */}
        <div className="flex items-center gap-2 p-3" onClick={(e) => e.preventDefault()}>
          <Stepper value={hour} label="Hour" onStep={(dir) => set(((hour - 1 + dir + 12) % 12) + 1, minute, pm)} />
          <span className="text-xs font-semibold text-ink-soft">:</span>
          <Stepper value={minute} label="Minute" onStep={(dir) => set(hour, (minute + dir + 60) % 60, pm)} />
          <button
            type="button"
            aria-label={`${pm ? 'PM' : 'AM'}, switch to ${pm ? 'AM' : 'PM'}`}
            onClick={() => set(hour, minute, !pm)}
            className="ml-1 rounded-lg border border-line bg-surface-muted px-2.5 py-1 text-xs font-medium text-ink hover:bg-line/60"
          >
            {pm ? 'PM' : 'AM'}
          </button>
          {value && (
            <button
              type="button"
              aria-label="Clear time"
              onClick={() => {
                onChange('')
                setOpen(false)
              }}
              className="ml-1 rounded p-1 text-ink-soft hover:bg-surface-muted hover:text-ink"
            >
              <X className="size-3.5" />
            </button>
          )}
        </div>
      </Popover>
    </div>
  )
}
