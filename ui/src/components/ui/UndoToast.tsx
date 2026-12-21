import { useEffect, useRef, useState } from 'react'
import { usePresence } from './usePresence'
import { dismissToast, lifetime, useCurrentToast, type Toast } from './undoToastStore'

// Undo toast: after an action that can be taken back (archiving a record), a bar at the bottom
// centre shows the message, an Undo button and a line that drains over 6 seconds. Hovering or
// focusing it pauses the countdown, so there is time to reach Undo. One at a time: a new toast
// replaces the old one. UndoToastLayer is mounted once, in the Shell; show toasts from anywhere
// with showUndoToast.

export function UndoToastLayer() {
  const toast = useCurrentToast()
  // the last toast keeps showing while it slides away
  const [shown, setShown] = useState<Toast | null>(toast)
  if (toast && toast !== shown) setShown(toast)
  const { mounted, closing, done } = usePresence(toast !== null)
  const [paused, setPaused] = useState(false)
  const left = useRef(lifetime)
  const started = useRef(0)

  // Count down while not paused; a new toast starts a fresh countdown.
  useEffect(() => {
    left.current = lifetime
  }, [toast?.id])
  useEffect(() => {
    if (!toast || paused) return
    started.current = performance.now()
    const t = setTimeout(() => dismissToast(toast.id), left.current)
    return () => {
      clearTimeout(t)
      left.current -= performance.now() - started.current
    }
  }, [toast, paused])

  if (!mounted || !shown) return null
  return (
    <div
      role="status"
      aria-live="polite"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      onAnimationEnd={(e) => closing && e.target === e.currentTarget && done()}
      className={`fixed bottom-6 left-1/2 z-50 w-[min(92vw,360px)] -translate-x-1/2 overflow-hidden rounded-xl border border-ink/80 bg-ink text-surface shadow-2xl ${
        closing ? 'toast-out pointer-events-none' : 'toast-in'
      }`}
    >
      <div className="flex items-center justify-between gap-3 px-4 py-3 text-xs">
        <span className="text-surface/85">{shown.message}</span>
        {shown.undo && (
          <button
            type="button"
            onClick={() => {
              shown.undo?.()
              dismissToast(shown.id)
            }}
            className="shrink-0 rounded font-semibold text-[#8fd18f] outline-none hover:text-white focus-visible:ring-2 focus-visible:ring-white/40"
          >
            Undo
          </button>
        )}
      </div>
      <div
        key={shown.id}
        aria-hidden="true"
        className="toast-bar h-0.5 w-full origin-left bg-[#8fd18f]"
        style={{ animationDuration: `${lifetime}ms`, animationPlayState: paused || closing ? 'paused' : 'running' }}
      />
    </div>
  )
}
