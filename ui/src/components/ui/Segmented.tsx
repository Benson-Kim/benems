import { useId } from 'react'
import { arrowNav } from '@/lib/arrowNav'
import { useSlidingPill } from '@/lib/useSlidingPill'
import { labelClass } from '@/lib/formStyles'

// A short fixed choice shown as pills in a tray, with a white pill that slides to the chosen
// one (the records Current / Archived toggle, currencies). Arrow keys move and choose, as in a
// radio group. Use it for a few short options that never change; longer lists use Select.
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
  disabled?: boolean
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  optionLabel = (o) => o,
  label,
  'aria-label': ariaLabel,
  size = 'md',
  disabled = false,
}: Readonly<SegmentedProps<T>>) {
  const { containerRef, registerItem, markerStyle, markerClass } = useSlidingPill(value)
  const labelId = useId()
  if (options.length === 0) return null
  const hasValue = options.includes(value)
  const sizes = {
    md: { tray: 'rounded-lg border border-line p-1 transition-[border-color,box-shadow] has-[:focus-visible]:border-action has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-action/15', pill: 'inset-y-1 rounded-md', button: 'rounded-md px-4 py-1.5 text-sm' },
    field: { tray: 'h-9 rounded-lg border border-line p-[3px] transition-[border-color,box-shadow] has-[:focus-visible]:border-action has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-action/15', pill: 'inset-y-[3px] rounded-md', button: 'rounded-md px-4 text-xs' },
    inline: { tray: 'h-7 rounded-md p-0.5', pill: 'inset-y-0.5 rounded-[5px]', button: 'rounded-[5px] px-2 text-[0.6875rem] font-semibold' },
  }[size]
  const tray = (
    <div
      ref={containerRef}
      role="radiogroup"
      aria-label={label ? undefined : ariaLabel}
      aria-labelledby={label ? labelId : undefined}
      aria-disabled={disabled || undefined}
      onKeyDown={(e) => arrowNav(e, true)}
      className={`relative flex w-fit shrink-0 bg-line/40 has-[button:disabled]:opacity-60 ${sizes.tray} ${disabled ? 'opacity-60' : ''}`}
    >
      <span
        aria-hidden="true"
        className={`${markerClass} pointer-events-none absolute left-0 bg-surface shadow-sm ${sizes.pill}`}
        style={markerStyle}
      />
      {options.map((option, index) => {
        const on = option === value
        const tabbable = on || (!hasValue && index === 0)
        return (
          <button
            key={option}
            ref={registerItem(option)}
            type="button"
            role="radio"
            aria-checked={on}
            disabled={disabled}
            tabIndex={tabbable ? 0 : -1}
            onClick={() => {
              if (!disabled && option !== value) onChange(option)
            }}
            className={`relative whitespace-nowrap font-medium transition-colors outline-none disabled:cursor-not-allowed ${sizes.button} ${
              on ? 'text-ink' : 'text-ink-soft enabled:hover:text-ink'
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
