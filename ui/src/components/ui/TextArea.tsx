import { useLayoutEffect, useRef, type TextareaHTMLAttributes } from 'react'
import { inputClass } from '@/lib/formStyles'

type Props = TextareaHTMLAttributes<HTMLTextAreaElement> & { value: string }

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
export function TextArea({ value, maxLength, rows = 3, className = '', ...props }: Readonly<Props>) {
  const ref = useRef<HTMLTextAreaElement>(null)

  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const start = el.offsetHeight
    el.style.height = 'auto'
    const end = el.scrollHeight + (el.offsetHeight - el.clientHeight)
    el.style.height = `${start}px`
    void el.offsetHeight
    el.style.height = `${end}px`
  }, [value])

  if (!maxLength) {
    return <textarea ref={ref} rows={rows} value={value} className={`${inputClass} autosize resize-none overflow-hidden ${className}`} {...props} />
  }

  const ratio = Math.min(1, value.length / maxLength)
  return (
    <div className="relative">
      <textarea
        ref={ref}
        rows={rows}
        value={value}
        maxLength={maxLength}
        className={`${inputClass} autosize resize-none overflow-hidden pb-7 ${className}`}
        {...props}
      />
      <span className="pointer-events-none absolute bottom-2 right-2.5 flex items-center gap-1.5">
        <span className="font-mono text-[10px] tabular-nums text-ink-soft">
          {value.length}/{maxLength}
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
            style={{ transition: 'stroke-dashoffset 140ms ease, stroke 180ms ease' }}
          />
        </svg>
      </span>
    </div>
  )
}
