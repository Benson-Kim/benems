import { useRef, useState, type KeyboardEvent } from 'react'
import { ChevronDown, ChevronUp, Clock, X } from 'lucide-react'
import { inputClass } from '@/lib/formStyles'
import { Popover } from './Popover'
import { useDirectionalSwap } from './useDirectionalSwap'

// A time of day: rolling hour and minute steppers with an AM/PM switch, on the shared Popover.
// The value is "HH:MM" on a 24-hour clock (as a native time input gives), '' when empty.

const pad = (n: number) => String(n).padStart(2, '0')

function partsOf(value: string) {
  const m = /^(\d{2}):(\d{2})$/.exec(value)
  const rawH = m ? Number(m[1]) : NaN
  const rawM = m ? Number(m[2]) : NaN
  const valid = Number.isInteger(rawH) && rawH >= 0 && rawH <= 23 && Number.isInteger(rawM) && rawM >= 0 && rawM <= 59
  const h24 = valid ? rawH : 9
  const minute = valid ? rawM : 0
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
function Stepper({
  value,
  min,
  max,
  pageStep = 1,
  label,
  onStep,
  onJump,
}: Readonly<{
  value: number
  min: number
  max: number
  pageStep?: number
  label: string
  onStep: (dir: -1 | 1, amount?: number) => void
  onJump?: (target: number) => void
}>) {
  const { swap: swapRoll, cancel: cancelRoll, style: rollStyle } = useDirectionalSwap('y', 9, 85)
  const [pendingRolls, setPendingRolls] = useState(0)
  const [outgoing, setOutgoing] = useState(value)
  const rolling = pendingRolls > 0
  const step = (dir: -1 | 1, amount = 1) => {
    if (!rolling) setOutgoing(value)
    setPendingRolls((n) => n + 1)
    onStep(dir, amount)
    swapRoll(dir, () => setPendingRolls((n) => Math.max(0, n - 1)))
  }
  const onKey = (e: KeyboardEvent) => {
    if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      e.preventDefault()
      step(e.key === 'ArrowUp' ? 1 : -1)
    } else if (e.key === 'PageUp' || e.key === 'PageDown') {
      e.preventDefault()
      step(e.key === 'PageUp' ? 1 : -1, pageStep)
    } else if (e.key === 'Home' && onJump) {
      e.preventDefault()
      cancelRoll()
      setPendingRolls(0)
      onJump(min)
    } else if (e.key === 'End' && onJump) {
      e.preventDefault()
      cancelRoll()
      setPendingRolls(0)
      onJump(max)
    }
  }
  return (
    <div className="flex flex-col items-center">
      <button type="button" tabIndex={-1} aria-label={`Increase ${label}`} onClick={() => step(1)} className="rounded p-0.5 text-ink-soft hover:text-ink">
        <ChevronUp aria-hidden="true" className="size-3.5" />
      </button>
      <div
        role="spinbutton"
        tabIndex={0}
        aria-label={label}
        aria-valuemin={min}
        aria-valuemax={max}
        aria-valuenow={value}
        aria-valuetext={pad(value)}
        onKeyDown={onKey}
        className="flex h-8 w-10 items-center justify-center overflow-hidden rounded border border-line focus-visible:border-action focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-action/15"
      >
        <span className="text-xs font-semibold tabular-nums text-ink" style={rollStyle('transform 140ms var(--ease-standard), opacity 140ms ease')}>
          {pad(rolling ? outgoing : value)}
        </span>
      </div>
      <button type="button" tabIndex={-1} aria-label={`Decrease ${label}`} onClick={() => step(-1)} className="rounded p-0.5 text-ink-soft hover:text-ink">
        <ChevronDown aria-hidden="true" className="size-3.5" />
      </button>
    </div>
  )
}

interface TimeFieldProps {
  id?: string
  value: string
  onChange: (value: string) => void
  placeholder?: string
  disabled?: boolean
  'aria-label'?: string
}

export function TimeField({ id, value, onChange, placeholder = 'Choose a time', disabled, 'aria-label': ariaLabel }: Readonly<TimeFieldProps>) {
  const [open, setOpen] = useState(false)
  const triggerRef = useRef<HTMLButtonElement>(null)
  if (disabled && open) setOpen(false)
  const { hour, minute, pm } = partsOf(value)
  const set = (h: number, m: number, p: boolean) => {
    if (!disabled) onChange(valueOf(h, m, p))
  }
  const openPicker = () => {
    if (disabled) return
    if (!value) set(hour, minute, pm)
    setOpen(true)
  }

  return (
    <div
      onKeyDown={(e) => {
        // Escape closes only the steppers, not a panel or dialog the field sits in.
        if (e.key !== 'Escape' || !open) return
        e.preventDefault()
        e.stopPropagation()
        e.nativeEvent.stopPropagation()
        setOpen(false)
        triggerRef.current?.focus()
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
            ref={triggerRef}
            id={id}
            type="button"
            disabled={disabled}
            aria-label={ariaLabel ? `${ariaLabel}: ${formatTime(value) || 'not set'}` : undefined}
            onClick={() => (open ? setOpen(false) : openPicker())}
            onKeyDown={(e) => {
              if (!disabled && !open && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
                e.preventDefault()
                openPicker()
              }
            }}
            className={`${inputClass} relative pr-10 text-left tabular-nums ${value ? '' : 'text-ink-soft'}`}
          >
            {formatTime(value) || placeholder}
            <Clock aria-hidden="true" className="pointer-events-none absolute right-3 top-1/2 size-4 -translate-y-1/2 text-ink-soft" />
          </button>
        }
      >
        {/* preventDefault: a click here must not reach a <label> around the field, whose default
            action would click the field and close the steppers */}
        <div className="flex items-center gap-2 p-3" onClick={(e) => e.preventDefault()}>
          <Stepper
            value={hour}
            min={1}
            max={12}
            label="Hour"
            onStep={(dir, amount = 1) => set((((hour - 1 + dir * amount) % 12) + 12) % 12 + 1, minute, pm)}
            onJump={(h) => set(h, minute, pm)}
          />
          <span className="text-xs font-semibold text-ink-soft" aria-hidden="true">:</span>
          <Stepper
            value={minute}
            min={0}
            max={59}
            pageStep={5}
            label="Minute"
            onStep={(dir, amount = 1) => set(hour, (((minute + dir * amount) % 60) + 60) % 60, pm)}
            onJump={(m) => set(hour, m, pm)}
          />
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
                triggerRef.current?.focus()
              }}
              className="ml-1 rounded p-1 text-ink-soft hover:bg-surface-muted hover:text-ink"
            >
              <X aria-hidden="true" className="size-3.5" />
            </button>
          )}
        </div>
      </Popover>
    </div>
  )
}
