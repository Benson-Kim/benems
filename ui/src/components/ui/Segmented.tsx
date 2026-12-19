import { useId } from 'react'
import { arrowNav } from '@/lib/arrowNav'
import { useSlidingPill } from '@/lib/useSlidingPill'
import { labelClass } from '@/lib/formStyles'

// A short fixed choice shown as pills in a tray, with a white pill that slides to the chosen
// one (the records Current / Archived toggle, KES / USD). Arrow keys move and choose, as in a
// radio group. Use it for two or three options that never change; longer lists use Select.
//
// Focus shows on the tray (or, inline, on the host field), never as an outline on one pill.
//
// size "field" matches the 36px form fields; with a label it renders its own (a div, not a
// <label>: a label would press the first pill whenever its text is clicked).

interface SegmentedProps<T extends string> {
  value: T
  options: readonly T[]
  onChange: (value: T) => void
  optionLabel?: (option: T) => string
  /** shown above, like a field label */
  label?: string
  'aria-label'?: string
  /** md: on its own; field: a 36px field; inline: inside a field, such as MoneyField */
  size?: 'md' | 'field' | 'inline'
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  optionLabel = (o) => o,
  label,
  'aria-label': ariaLabel,
  size = 'md',
}: Readonly<SegmentedProps<T>>) {
  const { containerRef, registerItem, markerStyle, markerClass } = useSlidingPill(value)
  const labelId = useId()
  const sizes = {
    md: { tray: 'rounded-lg border border-line p-1 transition-[border-color,box-shadow] has-[:focus-visible]:border-action has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-action/15', pill: 'inset-y-1 rounded-md', button: 'rounded-md px-4 py-1.5 text-sm' },
    field: { tray: 'h-9 rounded-lg border border-line p-[3px] transition-[border-color,box-shadow] has-[:focus-visible]:border-action has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-action/15', pill: 'inset-y-[3px] rounded-md', button: 'rounded-md px-4 text-xs' },
    inline: { tray: 'h-7 rounded-md p-0.5', pill: 'inset-y-0.5 rounded-[5px]', button: 'rounded-[5px] px-2 text-[11px] font-semibold' },
  }[size]
  const tray = (
    <div
      ref={containerRef}
      role="radiogroup"
      aria-label={label ? undefined : ariaLabel}
      aria-labelledby={label ? labelId : undefined}
      onKeyDown={(e) => arrowNav(e, true)}
      className={`relative flex w-fit shrink-0 bg-line/40 ${sizes.tray}`}
    >
      <span
        aria-hidden="true"
        className={`${markerClass} pointer-events-none absolute left-0 bg-surface shadow-sm ${sizes.pill}`}
        style={markerStyle}
      />
      {options.map((option) => {
        const on = option === value
        return (
          <button
            key={option}
            ref={registerItem(option)}
            type="button"
            role="radio"
            aria-checked={on}
            tabIndex={on ? 0 : -1}
            onClick={() => onChange(option)}
            className={`relative font-medium transition-colors outline-none ${sizes.button} ${
              on ? 'text-ink' : 'text-ink-soft hover:text-ink'
            }`}
          >
            {optionLabel(option)}
          </button>
        )
      })}
    </div>
  )
  if (!label) return tray
  return (
    <div>
      <div>
        <span id={labelId} className={labelClass}>
          {label}
        </span>
      </div>
      {tray}
    </div>
  )
}
