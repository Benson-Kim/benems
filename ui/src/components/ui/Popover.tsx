import { cloneElement, isValidElement, useEffect, useEffectEvent, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { placeBeside, visibleEdges } from './popoverRoom'
import { usePresence } from './usePresence'

interface PopoverProps {
  open: boolean
  onClose: () => void
  /** the button that toggles the popover; it gets aria-expanded */
  trigger: ReactNode
  /** names the panel for screen readers */
  label: string
  align?: 'left' | 'right'
  /** width and inner layout of the panel */
  className?: string
  /** Off when the trigger is a wrapper (such as a date field) whose own control already carries
   * aria-expanded; Escape then returns focus to the element marked data-popover-return. */
  ariaOnTrigger?: boolean
  /** Explicit ID for the dialog panel when ariaOnTrigger is false and the caller wires aria-controls itself. */
  panelId?: string
  /** For a list that can scroll: it stays within what is visible around the trigger, and its height is given as --popover-room. */
  fitsRoom?: boolean
  children: ReactNode
}

/**
 * A panel of controls under a button, such as a filter form. It grows from the trigger's corner like the Menu,
 * flips upward or shifts horizontally if it would overflow the viewport, closes on an outside click or Escape
 * (focus returns to the trigger without closing enclosing dialogs or parent popovers), and animates out before unmounting.
 */
export function Popover({ open, onClose, trigger, label, align = 'right', className = '', ariaOnTrigger = true, panelId, fitsRoom = false, children }: PopoverProps) {
  const generatedId = useId()
  const resolvedPanelId = panelId ?? generatedId
  const ref = useRef<HTMLDivElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const { mounted, closing, done } = usePresence(open)
  const [flipUp, setFlipUp] = useState(false)
  const onCloseEvent = useEffectEvent(onClose)

  // Flip above the trigger when overflowing the bottom edge, and nudge horizontally inside the viewport
  useLayoutEffect(() => {
    if (!open || !mounted) return
    const container = ref.current
    const panel = panelRef.current
    if (!container || !panel) return
    const triggerRect = container.getBoundingClientRect()
    // The height the panel has when nothing limits it
    panel.style.removeProperty('--popover-room')
    const edges = fitsRoom ? visibleEdges(container) : { top: 0, bottom: window.innerHeight }
    const place = placeBeside(triggerRect, edges, panel.offsetHeight)
    setFlipUp(place.flipUp)
    if (fitsRoom) panel.style.setProperty('--popover-room', `${place.room}px`)

    // Compute untransformed edges from triggerRect + offsetWidth so menu-in's initial scale(0.95) does not under-report width
    const panelWidth = panel.offsetWidth
    const panelRight = align === 'right' ? triggerRect.right : triggerRect.left + panelWidth
    const panelLeft = align === 'right' ? triggerRect.right - panelWidth : triggerRect.left
    let dx = 0
    if (panelRight > window.innerWidth - 8) {
      dx = window.innerWidth - 8 - panelRight
    } else if (panelLeft < 8) {
      dx = 8 - panelLeft
    }
    panel.style.translate = dx ? `${dx}px 0` : ''
  }, [open, mounted, align, fitsRoom])

  useEffect(() => {
    if (!open) return
    const onDown = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onCloseEvent()
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return
      // Yield to any open nested popover (e.g. a Select inside a FilterPopover)
      if (panelRef.current?.querySelector('[role="dialog"]:not([inert])')) return
      e.preventDefault()
      e.stopPropagation()
      onCloseEvent()
      const returnTarget =
        ref.current?.querySelector<HTMLElement>('[data-popover-return]:not([disabled])') ??
        ref.current?.querySelector<HTMLElement>('button:not([disabled])')
      returnTarget?.focus()
    }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('pointerdown', onDown)
      document.removeEventListener('keydown', onKey, true)
    }
  }, [open])

  const button =
    ariaOnTrigger && isValidElement<Record<string, unknown>>(trigger) && typeof trigger.type !== 'symbol'
      ? cloneElement(trigger, { 'aria-expanded': open, 'aria-haspopup': 'dialog', 'aria-controls': open ? resolvedPanelId : undefined })
      : trigger

  return (
    <div ref={ref} className="relative">
      {button}
      {mounted && (
        <div
          ref={panelRef}
          id={resolvedPanelId}
          role="dialog"
          aria-label={label}
          inert={closing}
          onAnimationEnd={(e) => closing && e.target === e.currentTarget && !e.pseudoElement && e.animationName === 'menu-out' && done()}
          style={{
            transformOrigin: `${flipUp ? 'bottom' : 'top'} ${align}`,
            ['--menu-dy' as string]: flipUp ? '4px' : '-4px',
          }}
          className={`absolute ${align === 'right' ? 'right-0' : 'left-0'} ${
            flipUp ? 'bottom-full mb-1.5' : 'top-full mt-1.5'
          } z-30 overflow-hidden rounded-xl border border-line bg-surface shadow-lg ${
            closing ? 'menu-out pointer-events-none' : 'menu-in'
          } ${className}`}
        >
          {children}
        </div>
      )}
    </div>
  )
}
