import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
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
const clampYear = (year: number) => Math.max(1, Math.min(9999, year))
const shift = (v: View, months: number): View => {
  const n = v.year * 12 + v.month + months
  const year = Math.floor(n / 12)
  if (year < 1) return { year: 1, month: 0 }
  if (year > 9999) return { year: 9999, month: 11 }
  return { year, month: ((n % 12) + 12) % 12 }
}

function dayClass(edge: boolean, between: boolean, today: boolean) {
  if (edge) return 'rounded bg-action font-semibold text-white'
  if (between) return 'bg-action/10 text-action'
  return `rounded hover:bg-surface-muted ${today ? 'font-semibold text-action' : 'text-ink'}`
}

/**
 * A month calendar: arrows slide to the next or previous month, a range shows
 * as filled days between two solid ends. The month label opens a year and month picker for
 * far-off dates such as a date of birth. Arrow keys move between days, Home/End between
 * week ends, and Page Up / Page Down (with Shift for years) between months.
 */
export function Calendar({ start, end, onPick, min, max }: Readonly<Props>) {
  const safeMin = min && partsOfIso(min) ? min : undefined
  const safeMax = max && partsOfIso(max) ? max : undefined
  const validStart = partsOfIso(start) ? start : ''
  const validEnd = end && partsOfIso(end) ? end : ''
  // Today, or the nearest day that may be chosen
  const opening = () => {
    const now = localTodayIso()
    if (validStart) return validStart
    if (safeMin && now < safeMin) return safeMin
    return safeMax && now > safeMax ? safeMax : now
  }
  const [view, setView] = useState<View>(() => viewOf(opening()))
  const [mode, setMode] = useState<Mode>('days')
  const [cursor, setCursor] = useState(opening)
  const focusCursor = useRef(false)
  const grid = useRef<HTMLDivElement>(null)
  const pendingViewRef = useRef<View | null>(null)
  const { swap: swapSlide, cancel: cancelSlide, style: slideStyle } = useDirectionalSwap('x', 20, 120)
  const today = localTodayIso()
  const range = end !== undefined

  // A date typed into the field turns the calendar to its month.
  const [followed, setFollowed] = useState(validStart)
  if (validStart !== followed) {
    setFollowed(validStart)
    if (validStart && !inView(validStart, view)) setView(viewOf(validStart))
    if (validStart) setCursor(validStart)
  }

  // Cancel synchronously in commitLayoutEffects so an expiring 120ms swap timer cannot fire
  // between commit and passive useEffect and overwrite the newly typed validStart month.
  useLayoutEffect(() => {
    pendingViewRef.current = null
    cancelSlide()
  }, [validStart, cancelSlide])

  // Abort an in-flight month swap if min/max bounds tighten past the pending target month.
  useLayoutEffect(() => {
    const pending = pendingViewRef.current
    if (!pending) return
    const out =
      (!!safeMin && isoOf(pending.year, pending.month, daysInMonth(pending.year, pending.month)) < safeMin) ||
      (!!safeMax && isoOf(pending.year, pending.month, 1) > safeMax)
    if (out) {
      pendingViewRef.current = null
      cancelSlide()
    }
  }, [safeMin, safeMax, cancelSlide])

  useEffect(() => {
    if (!focusCursor.current) return
    if (mode !== 'days') {
      focusCursor.current = false
      return
    }
    const target = grid.current?.querySelector<HTMLElement>(`[data-iso="${cursor}"]`)
    if (!target) return
    focusCursor.current = false
    target.focus()
  }, [cursor, view, mode])

  const abortSlide = () => {
    pendingViewRef.current = null
    cancelSlide()
  }

  const outOfBounds = (iso: string) => (!!safeMin && iso < safeMin) || (!!safeMax && iso > safeMax)
  const yearOutOfBounds = (year: number) =>
    (!!safeMin && isoOf(year, 11, 31) < safeMin) || (!!safeMax && isoOf(year, 0, 1) > safeMax)
  const monthOutOfBounds = (year: number, month: number) =>
    (!!safeMin && isoOf(year, month, daysInMonth(year, month)) < safeMin) || (!!safeMax && isoOf(year, month, 1) > safeMax)

  const changeMonth = (months: number) => {
    focusCursor.current = false
    const base = pendingViewRef.current ?? view
    const target = shift(base, months)
    if (target.year === base.year && target.month === base.month) return
    if (monthOutOfBounds(target.year, target.month)) return
    if (pendingViewRef.current && target.year === view.year && target.month === view.month) {
      abortSlide()
      return
    }
    pendingViewRef.current = target
    swapSlide(months > 0 ? 1 : -1, () => {
      if (pendingViewRef.current === target) pendingViewRef.current = null
      setView(target)
    })
  }

  const moveCursor = (move: number | 'month-back' | 'month-on' | 'year-back' | 'year-on' | 'week-start' | 'week-end') => {
    const base = partsOfIso(cursor) ? cursor : localTodayIso()
    const p = partsOfIso(base)!
    let next: string
    if (typeof move === 'number') next = addDays(base, move)
    else if (move === 'week-start') next = addDays(base, -weekdayOf(p.year, p.month, p.day))
    else if (move === 'week-end') next = addDays(base, 6 - weekdayOf(p.year, p.month, p.day))
    else {
      const delta = move === 'month-on' ? 1 : move === 'month-back' ? -1 : move === 'year-on' ? 12 : -12
      const v = shift({ year: p.year, month: p.month }, delta)
      next = isoOf(v.year, v.month, Math.min(p.day, daysInMonth(v.year, v.month)))
    }
    if (safeMin && next < safeMin) next = safeMin
    if (safeMax && next > safeMax) next = safeMax
    if (outOfBounds(next)) return
    if (next === cursor && inView(next, view) && !pendingViewRef.current) return
    focusCursor.current = true
    setCursor(next)
    if (inView(next, view)) {
      if (pendingViewRef.current) abortSlide()
      return
    }
    const target = viewOf(next)
    const pending = pendingViewRef.current
    if (pending && pending.year === target.year && pending.month === target.month) return
    const origin = pending ?? view
    const dir = target.year * 12 + target.month > origin.year * 12 + origin.month ? 1 : -1
    pendingViewRef.current = target
    swapSlide(dir, () => {
      if (pendingViewRef.current === target) pendingViewRef.current = null
      setView(target)
    })
  }

  const onGridKey = (e: KeyboardEvent) => {
    if (e.key === 'PageUp') {
      e.preventDefault()
      moveCursor(e.shiftKey ? 'year-back' : 'month-back')
      return
    }
    if (e.key === 'PageDown') {
      e.preventDefault()
      moveCursor(e.shiftKey ? 'year-on' : 'month-on')
      return
    }
    const moves: Record<string, number | 'week-start' | 'week-end'> = {
      ArrowLeft: -1,
      ArrowRight: 1,
      ArrowUp: -7,
      ArrowDown: 7,
      Home: 'week-start',
      End: 'week-end',
    }
    const move = moves[e.key]
    if (move === undefined) return
    e.preventDefault()
    moveCursor(move)
  }

  const count = daysInMonth(view.year, view.month)
  const lead = weekdayOf(view.year, view.month, 1)
  let tabbable = isoOf(view.year, view.month, 1)
  if (inView(cursor, view) && !outOfBounds(cursor)) tabbable = cursor
  else if (inView(validStart, view) && !outOfBounds(validStart)) tabbable = validStart
  else if (outOfBounds(tabbable)) {
    for (let d = 1; d <= count; d++) {
      const candidate = isoOf(view.year, view.month, d)
      if (!outOfBounds(candidate)) {
        tabbable = candidate
        break
      }
    }
  }

  const yearPageStart = Math.max(1, Math.min(9988, view.year - ((view.year - 1) % 12)))
  const prevMonth = shift(view, -1)
  const nextMonth = shift(view, 1)
  const prevDisabled =
    mode === 'months' ||
    (mode === 'years'
      ? yearPageStart <= 1 || (!!safeMin && isoOf(yearPageStart - 1, 11, 31) < safeMin)
      : (view.year === 1 && view.month === 0) || monthOutOfBounds(prevMonth.year, prevMonth.month))
  const nextDisabled =
    mode === 'months' ||
    (mode === 'years'
      ? yearPageStart + 11 >= 9999 || (!!safeMax && isoOf(yearPageStart + 12, 0, 1) > safeMax)
      : (view.year === 9999 && view.month === 11) || monthOutOfBounds(nextMonth.year, nextMonth.month))

  return (
    <div
      className="w-64 select-none p-3"
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) focusCursor.current = false
      }}
    >
      <div className="flex items-center justify-between">
        <button
          type="button"
          disabled={prevDisabled}
          aria-label={mode === 'years' ? 'Earlier years' : 'Previous month'}
          onClick={() => (mode === 'years' ? setView((v) => ({ ...v, year: clampYear(v.year - 12) })) : changeMonth(-1))}
          className={`rounded p-1 text-ink-soft hover:bg-surface-muted hover:text-ink disabled:cursor-not-allowed disabled:opacity-35 ${mode === 'months' ? 'invisible' : ''}`}
        >
          <ChevronLeft aria-hidden="true" className="size-4" />
        </button>
        <button
          type="button"
          aria-live="polite"
          aria-label={mode === 'days' ? `${monthLong[view.month]} ${view.year}, choose a month or year` : 'Back to the days'}
          onClick={() => {
            abortSlide()
            setMode((m) => (m === 'days' ? 'years' : 'days'))
          }}
          className="rounded px-2 py-1 text-xs font-semibold tabular-nums text-ink hover:bg-surface-muted"
        >
          {mode === 'years' ? `${yearPageStart} – ${yearPageStart + 11}` : `${monthShort[view.month]} ${view.year}`}
        </button>
        <button
          type="button"
          disabled={nextDisabled}
          aria-label={mode === 'years' ? 'Later years' : 'Next month'}
          onClick={() => (mode === 'years' ? setView((v) => ({ ...v, year: clampYear(v.year + 12) })) : changeMonth(1))}
          className={`rounded p-1 text-ink-soft hover:bg-surface-muted hover:text-ink disabled:cursor-not-allowed disabled:opacity-35 ${mode === 'months' ? 'invisible' : ''}`}
        >
          <ChevronRight aria-hidden="true" className="size-4" />
        </button>
      </div>

      {mode === 'years' && (
        <div className="mt-2 grid grid-cols-3 gap-1">
          {Array.from({ length: 12 }, (_, i) => yearPageStart + i).map((year) => {
            const disabled = yearOutOfBounds(year)
            return (
              <button
                key={year}
                type="button"
                disabled={disabled}
                aria-pressed={year === view.year}
                onClick={() => {
                  abortSlide()
                  setView((v) => ({ ...v, year }))
                  setMode('months')
                }}
                className={`h-9 rounded text-xs tabular-nums disabled:cursor-not-allowed disabled:opacity-35 ${year === view.year ? 'bg-action font-semibold text-white' : 'text-ink hover:bg-surface-muted'}`}
              >
                {year}
              </button>
            )
          })}
        </div>
      )}

      {mode === 'months' && (
        <div className="mt-2 grid grid-cols-3 gap-1">
          {monthShort.map((name, month) => {
            const disabled = monthOutOfBounds(view.year, month)
            return (
              <button
                key={name}
                type="button"
                disabled={disabled}
                aria-label={`${monthLong[month]} ${view.year}`}
                aria-pressed={month === view.month}
                onClick={() => {
                  abortSlide()
                  setView((v) => ({ ...v, month }))
                  setMode('days')
                }}
                className={`h-9 rounded text-xs disabled:cursor-not-allowed disabled:opacity-35 ${month === view.month ? 'bg-action font-semibold text-white' : 'text-ink hover:bg-surface-muted'}`}
              >
                {name}
              </button>
            )
          })}
        </div>
      )}

      {mode === 'days' && (
        <>
          <div className="mt-2 grid grid-cols-7 text-center text-[0.625rem] font-medium text-ink-soft" aria-hidden="true">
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
              style={slideStyle('transform 200ms var(--ease-standard), opacity 160ms ease')}
            >
              {Array.from({ length: lead }, (_, i) => (
                <span key={`lead-${i}`} className="h-7" />
              ))}
              {Array.from({ length: count }, (_, i) => {
                const day = i + 1
                const iso = isoOf(view.year, view.month, day)
                const edge = iso === validStart || (range && iso === validEnd)
                const between = range && !!validStart && !!validEnd && iso > validStart && iso < validEnd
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
                      abortSlide()
                      setCursor(iso)
                      onPick(iso)
                    }}
                    className={`h-7 text-[0.6875rem] disabled:cursor-not-allowed disabled:opacity-35 ${dayClass(edge, between, iso === today)}`}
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
