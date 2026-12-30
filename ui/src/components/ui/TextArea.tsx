import { useEffect, useId, useLayoutEffect, useRef, type TextareaHTMLAttributes } from 'react'
import { inputClass } from '@/lib/formStyles'

type Props = TextareaHTMLAttributes<HTMLTextAreaElement> & {
  value: string
  /** Shows the count only while somebody types here, or once little room is left. */
  hasQuietCount?: boolean
}

const ALMOST_FULL = 0.8
const RING = 2 * Math.PI * 9

function mixHex(from: string, to: string, t: number) {
  const a = Number.parseInt(from.slice(1), 16)
  const b = Number.parseInt(to.slice(1), 16)
  const channel = (shift: number) => {
    const x = (a >> shift) & 255
    const y = (b >> shift) & 255
    return Math.round(x + (y - x) * t)
  }
  return `rgb(${channel(16)} ${channel(8)} ${channel(0)})`
}

// The ring blends green to amber to red as the text nears its limit
function ringColour(ratio: number) {
  if (ratio <= 0.72) return '#006600'
  if (ratio <= 0.86) return mixHex('#006600', '#d97706', (ratio - 0.72) / 0.14)
  return mixHex('#d97706', '#BB0000', (ratio - 0.86) / 0.14)
}

/**
 * A textarea that grows with its text. Given maxLength it also shows how much is
 * used: a count and a ring that fills and warms as the limit nears.
 */
function syncTextareaHeight(el: HTMLTextAreaElement | null) {
  if (!el || el.offsetHeight === 0) return
  const isInitial = el.style.height === ''
  const start = el.offsetHeight
  el.style.height = 'auto'
  const end = el.scrollHeight + (el.offsetHeight - el.clientHeight)
  if (isInitial || end === start) {
    el.style.height = `${end}px`
    return
  }
  el.style.height = `${start}px`
  void el.offsetHeight
  el.style.height = `${end}px`
}

export function TextArea({
  value,
  maxLength,
  rows = 3,
  className = '',
  hasQuietCount = false,
  'aria-describedby': describedBy,
  ...props
}: Readonly<Props>) {
  const ref = useRef<HTMLTextAreaElement>(null)
  const counterId = useId()
  const text = value ?? ''

  const hasCounter = Boolean(maxLength && maxLength > 0)

  useLayoutEffect(() => {
    syncTextareaHeight(ref.current)
  }, [text, rows, hasCounter])

  useEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === 'undefined') return
    let lastWidth = el.clientWidth
    const observer = new ResizeObserver(() => {
      if (el.clientWidth !== lastWidth || (lastWidth === 0 && el.offsetHeight > 0)) {
        lastWidth = el.clientWidth
        syncTextareaHeight(el)
      }
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [hasCounter])

  if (!maxLength || maxLength <= 0) {
    return (
      <textarea
        ref={ref}
        rows={rows}
        value={text}
        aria-describedby={describedBy}
        className={`${inputClass} autosize resize-none overflow-hidden ${className}`}
        {...props}
      />
    )
  }

  const ratio = Math.min(1, text.length / maxLength)
  const atOrOverLimit = text.length >= maxLength
  const mergedDescribedBy = describedBy ? `${describedBy} ${counterId}` : counterId

  return (
    <div className="relative">
      <textarea
        ref={ref}
        rows={rows}
        value={text}
        maxLength={maxLength}
        aria-describedby={mergedDescribedBy}
        className={`peer ${inputClass} autosize resize-none overflow-hidden pb-7 ${className}`}
        {...props}
      />
      <span
        id={counterId}
        aria-live={ratio >= 0.86 ? 'polite' : undefined}
        className={`pointer-events-none absolute right-2.5 bottom-2 flex items-center gap-1.5 ${hasQuietCount && ratio < ALMOST_FULL ? 'opacity-0 transition-opacity peer-focus:opacity-100' : ''}`}
      >
        <span className={`font-mono text-[0.625rem] tabular-nums ${atOrOverLimit ? 'font-medium text-danger' : 'text-ink-soft'}`}>
          {text.length}/{maxLength}
        </span>
        <svg className="size-4 -rotate-90" viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="12" r="9" fill="none" stroke="var(--color-line)" strokeWidth="3" />
          <circle
            cx="12"
            cy="12"
            r="9"
            fill="none"
            stroke={ringColour(ratio)}
            strokeWidth="3"
            strokeDasharray={RING}
            strokeDashoffset={RING * (1 - ratio)}
            strokeLinecap="round"
            className="count-ring"
          />
        </svg>
      </span>
    </div>
  )
}
