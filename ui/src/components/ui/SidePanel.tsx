import { type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'
import { keepKeysInDialog, useDialog } from './useDialog'
import { usePresence } from './usePresence'
import { IconButton } from '@/components/ui/Button'

interface SidePanelProps {
  open: boolean
  onClose: () => void
  title: string
  subtitle?: string
  children: ReactNode
  footer?: ReactNode
  width?: string
}

export function SidePanel({ open, onClose, title, subtitle, children, footer, width = 'max-w-md' }: SidePanelProps) {
  const { dialogRef, bodyRef, titleId } = useDialog(open, onClose)
  const { mounted, closing, done } = usePresence(open)

  if (!mounted || typeof document === 'undefined' || !document.body) return null

  return createPortal(
    <div
      inert={closing}
      // Prevent React portal synthetic events from bubbling back to ancestor cards, rows, or forms.
      onClick={(e) => e.stopPropagation()}
      onContextMenu={(e) => e.stopPropagation()}
      onKeyDown={keepKeysInDialog}
      onSubmit={(e) => e.stopPropagation()}
      className={`fixed inset-0 z-50 flex justify-end ${closing ? 'pointer-events-none' : ''}`}
    >
      <div
        className={`absolute inset-0 bg-brand-navy/40 ${closing ? 'animate-backdrop-out' : 'animate-backdrop-in'}`}
        onClick={() => !closing && onClose()}
        aria-hidden="true"
      />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onAnimationEnd={(e) => closing && e.target === e.currentTarget && !e.pseudoElement && e.animationName === 'slide-out-right' && done()}
        className={`relative flex h-full w-full ${width} flex-col bg-surface shadow-xl outline-none ${
          closing ? 'animate-slide-out' : 'animate-slide-in'
        }`}
      >
        <div className="flex items-start justify-between gap-3 border-b border-line px-6 py-5">
          <div>
            <h2 id={titleId} className="text-lg font-bold text-ink">
              {title}
            </h2>
            {subtitle && <p className="mt-0.5 text-sm text-ink-soft">{subtitle}</p>}
          </div>
          <IconButton size="md" onClick={() => !closing && onClose()} aria-label="Close">
            <X className="size-5" />
          </IconButton>
        </div>

        <div ref={bodyRef} className="flex-1 overflow-y-auto px-6 py-5">
          {children}
        </div>

        {footer && <div className="flex justify-end gap-3 border-t border-line px-6 py-4">{footer}</div>}
      </div>
    </div>,
    document.body,
  )
}
