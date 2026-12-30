import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode, type TransitionEvent } from 'react'
import { Plus, X } from 'lucide-react'
import { Button } from './Button'

// An inline "add when missing" form: a select's dashed Create row opens it right under the
// field, with the typed name filled in. Saving adds the record, selects it and shows an
// "Added … · Undo" line (AddedNote).
//
// The caller keeps showing the last values while it closes (useKept), so the fields fold away
// with their text rather than blanking first.
//
// It is a <div>, not a <form>, because it usually sits inside the page's own form; Enter in a
// field creates, and Escape cancels.

interface CreateSectionProps {
  open: boolean
  title: string
  /** text of the create button, such as "Add team member" */
  createLabel: string
  busy?: boolean
  error?: string | null
  onCreate: () => void
  onCancel: () => void
  children: ReactNode
}

export function CreateSection({ open, title, createLabel, busy, error, onCreate, onCancel, children }: Readonly<CreateSectionProps>) {
  const body = useRef<HTMLDivElement>(null)
  // Opening waits for the select's menu to finish its 120ms exit, which plays over this same
  // spot; closing starts at once.
  const [shown, setShown] = useState(open)
  if (!open && shown) setShown(false)
  useEffect(() => {
    if (!open || shown) return
    const t = setTimeout(() => setShown(true), 130)
    return () => clearTimeout(t)
  }, [open, shown])

  // Opening puts the caret in the first field, after the typed name, ready to carry on. It must
  // not scroll yet: the page would jump while the section is still growing (see settled).
  useEffect(() => {
    if (!shown) return
    const first = body.current?.querySelector<HTMLInputElement>('input:not([type=checkbox]):not([type=radio])')
    first?.focus({ preventScroll: true })
    try {
      first?.setSelectionRange(first.value.length, first.value.length)
    } catch {
      // Input types such as email/number do not support setSelectionRange.
    }
  }, [shown])

  // Once fully open, bring the whole section into view if it ends below the fold, gently.
  const settled = (e: TransitionEvent<HTMLDivElement>) => {
    if (!shown || e.target !== e.currentTarget || e.pseudoElement || e.propertyName !== 'grid-template-rows') return
    const reduce = globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
    body.current?.scrollIntoView({ block: 'nearest', behavior: reduce ? 'auto' : 'smooth' })
  }

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      e.nativeEvent.stopPropagation()
      if (open && shown && !busy) onCancel()
    } else if (e.key === 'Enter' && e.target instanceof HTMLInputElement && e.target.type !== 'checkbox') {
      e.preventDefault()
      if (open && shown && !busy) onCreate()
    }
  }

  return (
    <div className="create-section" data-open={shown} inert={!shown} onTransitionEnd={settled}>
      <div className="create-section-clip">
        <div
          ref={body}
          role="group"
          aria-label={title}
          onKeyDown={onKeyDown}
          className="create-section-box mt-2 rounded-xl border border-action/20 bg-action/5 p-4"
        >
          <div className="mb-3 flex items-center justify-between">
            <span className="text-xs font-semibold text-ink">{title}</span>
            <button type="button" aria-label="Cancel" disabled={!open || busy} onClick={onCancel} className="rounded p-1 text-ink-soft hover:bg-surface hover:text-ink disabled:opacity-50">
              <X className="size-3.5" />
            </button>
          </div>
          <div className="space-y-3">{children}</div>
          {error && (
            <p role="alert" className="mt-3 text-[0.6875rem] text-danger">
              {error}
            </p>
          )}
          <div className="mt-3 flex justify-end gap-2">
            <Button type="button" size="sm" disabled={!open || busy} onClick={onCancel}>
              Cancel
            </Button>
            <Button type="button" size="sm" variant="primary" disabled={!open || busy} onClick={onCreate}>
              <Plus className="size-3.5" aria-hidden="true" />
              {createLabel}
            </Button>
          </div>
        </div>
      </div>
    </div>
  )
}

/** The line under a field after an inline add: "Added Zawadi Mutheu · Undo". */
export function AddedNote({ label, busy, onUndo }: Readonly<{ label: string; busy?: boolean; onUndo: () => void }>) {
  return (
    <p role="status" className="animate-content-in mt-1.5 flex items-center gap-1.5 text-[0.6875rem] text-ink-soft">
      Added {label}
      <span aria-hidden="true">·</span>
      <button type="button" disabled={busy} onClick={onUndo} className="font-medium text-action hover:underline disabled:opacity-50">
        Undo
      </button>
    </p>
  )
}
