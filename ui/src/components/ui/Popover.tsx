import { cloneElement, isValidElement, useEffect, useRef, type ReactNode } from 'react'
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
  children: ReactNode
}

/**
 * A panel of controls under a button, such as a filter form. It grows from the trigger's corner like the Menu,
 * closes on an outside click or Escape (focus returns to the trigger), and animates out before unmounting.
 */
export function Popover({ open, onClose, trigger, label, align = 'right', className = '', ariaOnTrigger = true, children }: PopoverProps) {
  const ref = useRef<HTMLDivElement>(null)
  const { mounted, closing, done } = usePresence(open)
  const close = useRef(onClose)
  useEffect(() => {
    close.current = onClose
  })

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) close.current()
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      close.current()
      ref.current?.querySelector<HTMLElement>('[data-popover-return], button')?.focus()
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const button = ariaOnTrigger && isValidElement<Record<string, unknown>>(trigger)
    ? cloneElement(trigger, { 'aria-expanded': open, 'aria-haspopup': 'dialog' })
    : trigger

  return (
    <div ref={ref} className="relative">
      {button}
      {mounted && (
        <div
          role="dialog"
          aria-label={label}
          inert={closing}
          onAnimationEnd={(e) => closing && e.target === e.currentTarget && done()}
          style={{ transformOrigin: `top ${align}` }}
          className={`absolute ${align === 'right' ? 'right-0' : 'left-0'} top-full z-30 mt-1.5 overflow-hidden rounded-xl border border-line bg-surface shadow-lg ${
            closing ? 'menu-out pointer-events-none' : 'menu-in'
          } ${className}`}
        >
          {children}
        </div>
      )}
    </div>
  )
}
