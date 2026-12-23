import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'
import { useKept, usePresence } from './usePresence'
import { dismissToast, lifetime, useCurrentToast } from './undoToastStore'

// Undo toast: after an action that can be taken back (archiving a record), a bar at the bottom
// centre shows the message, an Undo button and a line that drains over 6 seconds. Hovering or
// focusing it pauses the countdown, so there is time to reach Undo. One at a time: a new toast
// replaces the old one. UndoToastLayer is mounted once, in the Shell; show toasts from anywhere
// with showUndoToast.

export function UndoToastLayer() {
  const toast = useCurrentToast()
  // the last toast keeps showing while it slides away
  const shown = useKept(toast)
  const { mounted, closing, done } = usePresence(toast !== null)
  const [hovered, setHovered] = useState(false)
  const [focused, setFocused] = useState(false)
  const paused = hovered || focused
  const left = useRef(lifetime)

  // Count down while not paused; a new toast starts a fresh countdown and clears prior hover/focus pause.
  const [prevToastId, setPrevToastId] = useState(toast?.id)
  if (toast?.id !== prevToastId) {
    setPrevToastId(toast?.id)
    setHovered(false)
    setFocused(false)
  }
  const toastId = toast?.id
  useEffect(() => {
    left.current = lifetime
  }, [toastId])
  useEffect(() => {
    if (toastId === undefined || paused) return
    const started = performance.now()
    const remaining = Math.max(0, left.current)
    const t = setTimeout(() => dismissToast(toastId), remaining)
    return () => {
      clearTimeout(t)
      left.current = Math.max(0, left.current - (performance.now() - started))
    }
  }, [toastId, paused])

  if (!mounted || !shown || typeof document === 'undefined' || !document.body) return null
  return createPortal(
    <div
      role="status"
      aria-live="polite"
      aria-atomic="true"
      inert={closing}
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.stopPropagation()}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setFocused(false)
      }}
      onAnimationEnd={(e) => closing && e.target === e.currentTarget && !e.pseudoElement && e.animationName === 'toast-out' && done()}
      className={`fixed bottom-6 left-1/2 z-[60] w-[min(92vw,360px)] -translate-x-1/2 overflow-hidden rounded-xl border border-ink/80 bg-ink text-surface shadow-2xl ${
        closing ? 'toast-out pointer-events-none' : 'toast-in'
      }`}
    >
      <div className="flex items-center justify-between gap-3 px-4 py-3 text-xs">
        <span className="text-surface/85">{shown.message}</span>
        <div className="flex shrink-0 items-center gap-2">
          {shown.undo && (
            <button
              type="button"
              disabled={closing}
              onClick={() => {
                if (closing) return
                const runUndo = shown.undo
                dismissToast(shown.id)
                try {
                  runUndo?.()
                } catch {
                  // Undo callback threw; toast is already dismissed so UI stays responsive.
                }
              }}
              className="rounded font-semibold text-[#8fd18f] outline-none hover:text-white focus-visible:ring-2 focus-visible:ring-white/40"
            >
              Undo
            </button>
          )}
          <button
            type="button"
            disabled={closing}
            aria-label="Dismiss notification"
            onClick={() => {
              if (!closing) dismissToast(shown.id)
            }}
            className="rounded p-0.5 text-surface/65 outline-none hover:text-white focus-visible:ring-2 focus-visible:ring-white/40"
          >
            <X className="size-3.5" aria-hidden="true" />
          </button>
        </div>
      </div>
      <div
        key={shown.id}
        aria-hidden="true"
        className="toast-bar h-0.5 w-full origin-left bg-[#8fd18f]"
        style={{ animationDuration: `${lifetime}ms`, animationPlayState: paused || closing ? 'paused' : 'running' }}
      />
    </div>,
    document.body,
  )
}
