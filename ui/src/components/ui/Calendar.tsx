import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { addDays, daysInMonth, isoOf, localTodayIso, partsOfIso, weekdayOf } from '@/lib/dates'
import { useDirectionalSwap } from './useDirectionalSwap'

const monthShort = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const monthLong = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const weekdays = ['S', 'M', 'T', 'W', 'T', 'F', 'S']
const weekdayNames = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']

type View = { year: number; month: number }
type Mode = 'days' | 'months' | 'years'

interface Props {
  /** the chosen date, or the start of a range; ISO or '' */
  start: string
  /** the end of a range; leave out for a single date */
  end?: string
  onPick: (iso: string) => void
  min?: string
  max?: string
}

const viewOf = (iso: string): View => {
  const p = partsOfIso(iso) ?? partsOfIso(localTodayIso())!
  return { year: p.year, month: p.month }
}
const inView = (iso: string, v: View) => {
  const p = partsOfIso(iso)
  return !!p && p.year === v.year && p.month === v.month
}
const shift = (v: View, months: number): View => {
  const n = v.year * 12 + v.month + months
  return { year: Math.floor(n / 12), month: n % 12 }
}

function dayClass(edge: boolean, between: boolean, today: boolean) {
  if (edge) return 'rounded bg-action font-semibold text-white'
  if (between) return 'bg-action/10 text-action'
  return `rounded hover:bg-surface-muted ${today ? 'font-semibold text-action' : 'text-ink'}`
}

/**
 * A month calendar: arrows slide to the next or previous month, a range shows
 * as filled days between two solid ends. The month label opens a year and month picker for
 * far-off dates such as a date of birth. Arrow keys move between days, Page Up and Page
 * Down between months.
 */
export function Calendar({ start, end, onPick, min, max }: Readonly<Props>) {
  const [view, setView] = useState<View>(() => viewOf(start))
  const [mode, setMode] = useState<Mode>('days')
  const [cursor, setCursor] = useState(start || localTodayIso())
  const focusCursor = useRef(false)
  const grid = useRef<HTMLDivElement>(null)
  const slide = useDirectionalSwap('x', 20, 120)
  const today = localTodayIso()
  const range = end !== undefined

  // A date typed into the field turns the calendar to its month.
  const [followed, setFollowed] = useState(start)
  if (start !== followed) {
    setFollowed(start)
    if (start && !inView(start, view)) setView(viewOf(start))
    if (start) setCursor(start)
  }

  useEffect(() => {
    if (!focusCursor.current) return
    focusCursor.current = false
    grid.current?.querySelector<HTMLElement>(`[data-iso="${cursor}"]`)?.focus()
  }, [cursor, view])

  const changeMonth = (months: number) => slide.swap(months > 0 ? 1 : -1, () => setView((v) => shift(v, months)))

  const outOfBounds = (iso: string) => (!!min && iso < min) || (!!max && iso > max)

  const moveCursor = (days: number | 'month-back' | 'month-on') => {
    const p = partsOfIso(cursor)!
    let next: string
    if (typeof days === 'number') next = addDays(cursor, days)
    else {
      const v = shift({ year: p.year, month: p.month }, days === 'month-on' ? 1 : -1)
      next = isoOf(v.year, v.month, Math.min(p.day, daysInMonth(v.year, v.month)))
    }
    focusCursor.current = true
    setCursor(next)
    if (!inView(next, view)) {
      const target = viewOf(next)
      const dir = target.year * 12 + target.month > view.year * 12 + view.month ? 1 : -1
      slide.swap(dir, () => setView(target))
    }
  }

  const onGridKey = (e: KeyboardEvent) => {
    const moves: Record<string, number | 'month-back' | 'month-on'> = {
      ArrowLeft: -1,
      ArrowRight: 1,
      ArrowUp: -7,
      ArrowDown: 7,
      PageUp: 'month-back',
      PageDown: 'month-on',
    }
    const move = moves[e.key]
    if (move === undefined) return
    e.preventDefault()
    moveCursor(move)
  }

  const count = daysInMonth(view.year, view.month)
  const lead = weekdayOf(view.year, view.month, 1)
  let tabbable = isoOf(view.year, view.month, 1)
  if (inView(cursor, view)) tabbable = cursor
  else if (inView(start, view)) tabbable = start

  const yearPageStart = view.year - (view.year % 12)

  return (
    <div className="w-64 select-none p-3">
      <div className="flex items-center justify-between">
        <button
          type="button"
          aria-label={mode === 'years' ? 'Earlier years' : 'Previous month'}
          onClick={() => (mode === 'years' ? setView((v) => ({ ...v, year: v.year - 12 })) : changeMonth(-1))}
          className={`rounded p-1 text-ink-soft hover:bg-surface-muted hover:text-ink ${mode === 'months' ? 'invisible' : ''}`}
        >
          <ChevronLeft className="size-4" />
        </button>
        <button
          type="button"
          aria-live="polite"
          aria-label={mode === 'days' ? `${monthLong[view.month]} ${view.year}, choose a month or year` : 'Back to the days'}
          onClick={() => setMode(mode === 'days' ? 'years' : 'days')}
          className="rounded px-2 py-1 text-xs font-semibold tabular-nums text-ink hover:bg-surface-muted"
        >
          {mode === 'years' ? `${yearPageStart} – ${yearPageStart + 11}` : `${monthShort[view.month]} ${view.year}`}
        </button>
        <button
          type="button"
          aria-label={mode === 'years' ? 'Later years' : 'Next month'}
          onClick={() => (mode === 'years' ? setView((v) => ({ ...v, year: v.year + 12 })) : changeMonth(1))}
          className={`rounded p-1 text-ink-soft hover:bg-surface-muted hover:text-ink ${mode === 'months' ? 'invisible' : ''}`}
        >
          <ChevronRight className="size-4" />
        </button>
      </div>

      {mode === 'years' && (
        <div className="mt-2 grid grid-cols-3 gap-1">
          {Array.from({ length: 12 }, (_, i) => yearPageStart + i).map((year) => (
            <button
              key={year}
              type="button"
              aria-pressed={year === view.year}
              onClick={() => {
                setView((v) => ({ ...v, year }))
                setMode('months')
              }}
              className={`h-9 rounded text-xs tabular-nums ${year === view.year ? 'bg-action font-semibold text-white' : 'text-ink hover:bg-surface-muted'}`}
            >
              {year}
            </button>
          ))}
        </div>
      )}

      {mode === 'months' && (
        <div className="mt-2 grid grid-cols-3 gap-1">
          {monthShort.map((name, month) => (
            <button
              key={name}
              type="button"
              aria-label={`${monthLong[month]} ${view.year}`}
              aria-pressed={month === view.month}
              onClick={() => {
                setView((v) => ({ ...v, month }))
                setMode('days')
              }}
              className={`h-9 rounded text-xs ${month === view.month ? 'bg-action font-semibold text-white' : 'text-ink hover:bg-surface-muted'}`}
            >
              {name}
            </button>
          ))}
        </div>
      )}

      {mode === 'days' && (
        <>
          <div className="mt-2 grid grid-cols-7 text-center text-[10px] font-medium text-ink-soft" aria-hidden="true">
            {weekdays.map((d, i) => (
              <span key={weekdayNames[i]} className="py-1">
                {d}
              </span>
            ))}
          </div>
          <div className="overflow-hidden">
            <div
              ref={grid}
              role="group"
              aria-label={`${monthLong[view.month]} ${view.year}`}
              onKeyDown={onGridKey}
              className="grid grid-cols-7 gap-y-0.5 text-center tabular-nums"
              style={slide.style('transform 200ms var(--ease-standard), opacity 160ms ease')}
            >
              {Array.from({ length: lead }, (_, i) => (
                <span key={`lead-${i}`} className="h-7" />
              ))}
              {Array.from({ length: count }, (_, i) => {
                const day = i + 1
                const iso = isoOf(view.year, view.month, day)
                const edge = iso === start || (range && iso === end)
                const between = range && !!start && !!end && iso > start && iso < end
                const disabled = outOfBounds(iso)
                return (
                  <button
                    key={iso}
                    type="button"
                    data-iso={iso}
                    tabIndex={iso === tabbable ? 0 : -1}
                    disabled={disabled}
                    aria-pressed={edge}
                    aria-current={iso === today ? 'date' : undefined}
                    aria-label={`${weekdayNames[weekdayOf(view.year, view.month, day)]} ${day} ${monthLong[view.month]} ${view.year}`}
                    onClick={() => {
                      setCursor(iso)
                      onPick(iso)
                    }}
                    className={`h-7 text-[11px] disabled:cursor-not-allowed disabled:opacity-35 ${dayClass(edge, between, iso === today)}`}
                  >
                    {day}
                  </button>
                )
              })}
            </div>
          </div>
        </>
      )}
    </div>
  )
}
